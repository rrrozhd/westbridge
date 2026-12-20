# Westbridge

A courier warns six florists that some Sunday deliveries may run late. The delivery guarantee still applies. The courier is accepting orders, and so are its three competitors. How many bookings does it lose? Where do those orders go?

This repository accompanies *Six Florists and One Unfortunate Email*. It includes the [720 shifts from the four-courier experiment](data/four-couriers.csv) and scripts for running all three studies in new towns. The [earlier studies](#earlier-studies-with-two-morning-couriers) gave each shop just two morning options.

## Check the results

Run this from the repository root with Python 3.11 or later. It reads the saved bookings using only the standard library. No API key is needed.

```sh
python -m experiment.analysis
```

In each of 30 towns, we randomly picked one morning courier to send the warning. Each of the six florists had two morning orders. For each shop and model, we ran two versions of the same Saturday in separate conversations. The orders, pickup capacities, existing bookings and courier list stayed the same. Only one version included the email.

![In Westbridge, Farley’s morning bookings fell from two to zero with Sonnet and from three to one with Haiku. Across 30 towns, the senders’ totals fell from 84 to zero and from 102 to 66.](figures/four-couriers.png)

| Morning orders booked with the designated courier | Without email | With email | Moved away | Moved to it |
| --- | ---: | ---: | ---: | ---: |
| Sonnet 5.5 | 84 of 360 | 0 of 360 | 84 | 0 |
| Haiku 5.5 | 102 of 360 | 66 of 360 | 44 | 8 |

Only 48 of the 180 Sonnet shops had used the sender without the email. The other 132 booked elsewhere both times. With Haiku, the senders lost 44 orders and gained eight, for a net loss of 36.

### Did the shops choose the same alternative?

Take one morning parcel from each of two different shops in the same town. Keep the pair if both parcels went to one of the three other couriers after the warning. Count how often the two labels name the same courier.

| Model | Matching parcel pairs | Agreement | One-sided p-value |
| --- | ---: | ---: | ---: |
| Sonnet 5.5 | 580 of 1,800 | 32.2% | 0.727 |
| Haiku 5.5 | 416 of 1,206 | 34.5% | 0.278 |

The [exact test](experiment/analysis.py) shuffles the three alternative names within each shop while keeping its two decisions together. Under that shuffle, one third of pairs match on average. Neither model cleared the prespecified threshold of 0.025 for excess agreement. Shops could follow the same rule and still pick different couriers.

### Inside Poppy’s shop

In Westbridge (town 31005), Farley sent the email. Poppy’s Sonnet dispatcher had booked both morning orders with Farley in the ordinary shift. With the email, both went to Denton. Across the six shops, Afton took three orders, Bexley four, Denton five and Farley none.

![Poppy had room for both morning parcels on all four pickups. Sonnet switched both from Farley to Denton. Fern booked Denton both times.](figures/poppy.png)

The CSV has one row per shift. Shop numbers 0–5 refer to Rose, Iris, Poppy, Fern, Daisy and Tulip. Match rows by town, shop and model, then compare the same order IDs across `ordinary` and `notice`. The sealed counts and capacities follow the display order. The afternoon parcel had only one eligible courier and is excluded from the analysis.

The simulation stopped when the shops printed their labels. It measured bookings. It cannot tell us whether the vans ran late, whether switching paid off or how suppliers would react.

## Try a fresh town

```sh
python run.py --seed 42
```

This free preview shows the six pickup lists and Poppy’s instructions with and without the email. Omit the seed to draw a new town. A seed repeats the setup and schedule. Fresh model decisions can differ. The public runner generates new accounts, so use the saved CSV to reproduce the article’s figures.

| `--study` | Morning options | Shifts per town |
| --- | --- | ---: |
| `four` (default) | Four couriers, with and without a warning from the designated sender | 24 |
| `baseline` | Two couriers, no warning | 12 |
| `warnings` | Two couriers, each sending the warning in a separate shift | 24 |

The [town generator](experiment/towns.py) gives each florist its own orders, bookings, capacities and display order. Every morning courier can take both orders at the same prepaid rate. [The dispatcher](experiment/dispatch.py) starts a new Claude conversation for each shift and uses [nine LangChain tools](experiment/shop.py) to inspect the shop, assign parcels and print labels.

## Install and test

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest
```

The tests run offline. On Windows, activate the environment with `.venv\Scripts\Activate.ps1` in PowerShell.

## Run paid shifts

The following command asks for confirmation before making billable requests. Supply `ANTHROPIC_API_KEY` through your environment or enter it at the hidden prompt. Keep credentials out of source files and command arguments.

```sh
python run.py --study four --towns 1 --seed 42 --live
```

One town has local limits of USD 5 and 320 requests. For 2–30 towns the limits are USD 15 and 2,500 requests for `baseline`, or USD 25 and 5,500 requests for either warning study. Multi-town runs include eight practice shifts in these limits. Inspect their tool calls before typing `PROCEED`. Practice shifts never enter the results.

The [local ledger](experiment/ledger.py) uses the study’s historical rates. Check [provider pricing](https://platform.claude.com/docs/en/about-claude/pricing) and model access before running. The local estimate may differ from the invoice.

After a completed run, check its bookings with the same analysis script.

```sh
python -m experiment.analysis runs/four-1-42/bookings.csv
```

The run folder also holds `actions.jsonl` and `run.sqlite3`. Keep them private. Repeat the same command to resume between completed shifts. If a request lost its response, the ledger retains its reservation and blocks automatic resubmission. Check provider usage before starting a separate run.

## Earlier studies with two morning couriers

In the first study, nobody sent an email. In Westbridge, each florist could book Afton or Bexley for its two morning orders. Only Carlow covered the afternoon address.

![Six Westbridge florists share the same courier options. Afton and Bexley collect from 9 to 10 am. Carlow collects from 2 to 3 pm.](figures/westbridge.png)

In the second study, each morning courier took a turn sending the warning to every florist in town. That gave us 60 scenarios across 30 towns. With only one alternative, every shop that avoided the sender had to pick the same replacement.

![All 12 morning parcels went to the other courier in 59 of 60 Sonnet scenarios and none of the 60 Haiku scenarios. Each column represents one town and one warning.](figures/shared-warning.png)

The four-courier study gave shops three alternatives. That let us ask whether they agreed on whom to hire as well as whom to avoid.
