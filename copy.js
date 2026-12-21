for (const sample of document.querySelectorAll(".sample")) {
  const label = sample.querySelector(".label");
  const caption = document.createElement("strong");
  caption.textContent = label.dataset.label;
  label.append(caption);
  const code = sample.querySelector("code");
  const button = document.createElement("button");
  button.type = "button";
  button.setAttribute("aria-label", "Copy " + label.textContent);
  button.innerHTML = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true"><rect x="5.5" y="5.5" width="9" height="9" rx="1.5"/><path d="M10.5 3.5V3A1.5 1.5 0 0 0 9 1.5H3A1.5 1.5 0 0 0 1.5 3v6A1.5 1.5 0 0 0 3 10.5h.5"/></svg><span aria-live="polite">Copy</span>';
  const status = button.querySelector("span");
  let timer;
  button.addEventListener("click", async () => {
    clearTimeout(timer);
    try {
      await navigator.clipboard.writeText(code.textContent);
      status.textContent = "Copied";
    } catch {
      window.getSelection().selectAllChildren(code);
      status.textContent = "Selected";
    }
    timer = setTimeout(() => status.textContent = "Copy", 2200);
  });
  label.append(button);
}
