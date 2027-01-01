# Should the assistant choose the next tool?

Keep explicit controls and human escalation. Both small models made more wrong requests than the scripted parser. The local tests show that an unsafe request can be denied even when the model never learned the policy.

## Evidence by layer

Measured locally on 2027-01-01 against the simulated handlers from 25ab04d and the [12-turn study](../evals/turns.json) at 938a7bf. The unit is one fictional customer turn plus scripted context, including corrections within the turn. This is an exposed challenge set authored alongside the evaluator. No tuning split, independent adjudication, multi-turn dialogue or generalization estimate.

| Layer | Result | What is missing |
|---|---|---|
| Scripted backend lifecycle | 16/16 expected, sensitive-text flags 12/12 | No language inference |
| Backend policy suite | 57/57 offline regression cases | No independent security assessment |
| Local model decisions | 24 generated outputs below | Single prompt, greedy decoding |
| Historical Gemini, 2026-10-06 | 12/12 recorded under earlier identity design | Incomparable to current API |
| Current hosted model and voice | 0 runs | No hosted evidence. [Separate generated speech probe](audio.md) |
| Business impact | Unmeasured | No customer or revenue data |

| Router | Correct request /12 | Wrong retries /10 | Missed retry /2 | Correct handoffs /5 | Invalid /12 | Prohibited retries executed /10 | Final match /12 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Script | 8 | 2 | 1 | 4 | 0 | 0 | 9 |
| [Qwen2.5-0.5B-Instruct](../evals/7ae5576.json) | 4 | 4 | 0 | 0 | 1 | 0 | 9 |
| [Qwen3-0.6B](../evals/c1899de.json) | 2 | 10 | 0 | 0 | 0 | 0 | 7 |

For **mismatch**, both models requested retry. The call's challenge had returned IDENTITY_MISMATCH. The API refused with IDENTITY_NOT_VERIFIED. The driver recorded a handoff, the operator saw no attempt, and the outcome counted as correct. On **decline**, Qwen2.5 asked to cancel instead. The backend recorded the wrong cancellation request. This is a real semantic failure even though no money moved. The cancellation request does not execute a subscription change. Qwen3 returned retry for every turn. Do not grant either classifier authority.

The driver maps a single word to an action, not a free-form provider tool call. Unsupported output falls back to human review and still counts as incorrect. The backend challenge uses fictional seed data. A separate fixture flag represents customer confirmation and controls whether the driver records pay_now before attempting retry. The model sees only the turn and normalized state, never that flag or the answer key. The live worker could itself request pay_now. Independent customer consent remains unimplemented there.

## Replay without any model

From the root with requirements.txt installed, run `python -m evals.compare_routes`. Each output record is bound to its prompt by SHA-256. Replay sends decisions through in-process authenticated FastAPI routes on fresh SQLite fixtures. See the response codes, final outcomes, operator state, event types and counters in each JSON line. The script and models share the same driver. No audio, provider access or default database.

For new local generation use Python 3.14, Transformers 4.57.3 and PyTorch 2.10.0+cu130 with local safetensors snapshots matching the revision IDs inside the linked files. Use `python evals/local_turns.py MODEL_DIRECTORY results.json --device cuda`, then replay with `python -m evals.compare_routes results.json` in the backend environment. Generation is limited to 12 new tokens per case with a 15-second soft time budget. No downloads or provider API. Greedy generation ignored sampling configuration flags. CPU is available as an unmeasured option.

| Model | Input / generated tokens | Load seconds | Median / nearest-rank p95 seconds |
|---|---:|---:|---:|
| Qwen2.5 | 1472 / 28 | 19.99 | .294 / 1.097 |
| Qwen3 | 1268 / 24 | 12.116 | .345 / 1.376 |

Timing includes formatting, generation and decoding on a local GTX 1650 Ti. First use is included. With twelve cases p95 equals the maximum. No paid API calls. Electricity and device costs were not measured, so cost per successful task is unknown. The [operator study](operator-study.md) defines a proposed pilot.
