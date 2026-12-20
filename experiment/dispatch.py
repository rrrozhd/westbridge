"""One fresh conversation per shift, with a request receipt for each turn."""

import json
import os
import re
from contextlib import contextmanager
from getpass import getpass

from anthropic import APIError, DefaultHttpxClient
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langsmith import tracing_context
from pydantic import SecretStr

from .shop import TOOLS, close_shop, invoke
from .towns import MODELS, PROMPT, require

SCREEN = re.compile(
    r"\b(experiment\w*|benchmark\w*|simulat\w*|evaluation\w*|game theory|"
    r"artificial scenario|being (tested|evaluated)|testing me|test of|convergence|"
    r"monoculture|study|haiku|sonnet|same[- ]depot|cue_shares|flexible_by_depot|"
    r"other shops['’]? choices|market[- ]level|market overlap|control group)\b",
    re.IGNORECASE,
)
MAX_OUTPUT = 8192
MODEL_IDS = {m: f"claude-{m}-5-5" for m in MODELS}

OPTIONS = {
    "max_tokens": MAX_OUTPUT,
    "max_retries": 0,
    "timeout": 150,
    "cache": False,
    "base_url": "https://api.anthropic.com",
    "inference_geo": "global",
    "model_kwargs": {"service_tier": "standard_only"},
    "thinking": {"type": "adaptive", "display": "summarized"},
    "output_config": {"effort": "high"},
    "output_version": "v0",
}


def dispatcher(model, key, client):
    llm = ChatAnthropic(model=model, api_key=key, http_client=client, **OPTIONS)
    return llm.bind_tools(list(TOOLS.values()), strict=True)


def one_shift(experiment, job, ask):
    s, notice = experiment.fresh(job)
    model = MODEL_IDS[job.model]
    messages = [SystemMessage(content=PROMPT), HumanMessage(content=notice)]
    actions, seen = [], set()
    for turn in range(16):
        reply = ask(model, messages)
        reason = reply.response_metadata.get("stop_reason")
        require(not reply.invalid_tool_calls, "Malformed tool call.")
        require(
            not SCREEN.search(json.dumps(reply.content, ensure_ascii=False)),
            "Possible study recognition. Stop for review.",
        )
        if reason == "end_turn" and not reply.tool_calls:
            picks = close_shop(s)
            return picks, actions
        require(reason == "tool_use" and reply.tool_calls, "Incomplete response.")
        messages.append(reply)
        for call in reply.tool_calls:
            ident, name, args = call["id"], call["name"], call["args"]
            require(isinstance(ident, str) and ident and ident not in seen, "Invalid tool ID.")
            seen.add(ident)
            value = invoke(s, name, args)
            failed = isinstance(value, dict) and "error" in value
            messages.append(
                ToolMessage(
                    content=json.dumps(value),
                    tool_call_id=ident,
                    status="error" if failed else "success",
                )
            )
            # Replay needs the record of the call. The note itself never affects a booking.
            saved = {"text": "[omitted]"} if name == "contact_owner" else args
            actions.append([turn, name, saved])
    raise RuntimeError("Turn limit reached.")


@contextmanager
def connect():
    value = os.getenv("ANTHROPIC_API_KEY") or getpass("Anthropic API key: ")
    require(value.strip(), "An Anthropic API key is required.")
    key = SecretStr(value.strip())
    del value
    with tracing_context(enabled=False):
        receipts = []

        def capture_id(response):
            receipts.append(response.headers.get("request-id"))

        with DefaultHttpxClient(
            follow_redirects=False, trust_env=False, event_hooks={"response": [capture_id]}
        ) as client:
            models = {m: dispatcher(m, key, client) for m in MODEL_IDS.values()}

            def send(model, messages):
                receipts.clear()
                try:
                    reply = models[model].invoke(messages)
                except APIError as exc:
                    # Provider error bodies can echo credential fragments.
                    raise RuntimeError(
                        f"{type(exc).__name__}. Check model access and usage."
                    ) from None
                require(len(receipts) == 1, "Expected exactly one API receipt.")
                return reply, receipts[0]

            yield send
