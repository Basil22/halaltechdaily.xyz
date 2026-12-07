# Gemini filtering: local review evidence

Validation date: 29 November 2026. Implementation is local. No push, deployment, production setting update, real email, Telegram message, or live Gemini request occurred. The user has not verified the API project’s Free tier; a Google Pro subscription is not project-tier evidence.

## Implementation and automated checks

Newsletter, preview, sample, and regional runs share article-level classification before selection and subscriber processing. Off is the default. Admin mode controls, moderator-only reports, content-aware caching, shared atomic quotas/circuit state, bounded retries, deadline-aware fallback, atomic reports, and an evaluation harness are implemented. See [operation and reproduction instructions](GEMINI_CLASSIFIER.md).

Automated checks: **48 tests passed** (21 classifier tests and 27 integration/evaluation tests). Python compilation, Git whitespace checks, and a mock legacy-runner smoke test also passed. Network requests were blocked in functional tests. Tests cover thresholds; invalid/partial/shuffled answers; grouped and instruction-containing input; repeated/changed/expired content; model/criteria changes; retries, auth/model failures, rate limits, quota reset, circuit recovery; corrupt/locked cache and failed report writes; all-source fixtures; slot replacement; empty delivery; shared entry points; permissions, origin checks, and redaction.

## Delivery capacity with a fixed article pool

The actual pipeline rendered and processed synthetic subscribers in an isolated temporary database. Recording fakes checked personalized links, disabled-hadith preferences, send counts, and the unchanged 0.6-second pacing. Off and Review HTML digests matched at each size. No rendered email bodies were retained by the fakes. All model responses in this table are synthetic.

| Subscribers | Off processing | Review processing | Review rendering | Review classifier phase | Review model calls | Review cache hits | Review delivery overhead | Estimated Review duration with pacing |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 | 0.73s | 0.66s | 0.26s | 0.041s | 10 | 20 | -10.11% | 1.01 min |
| 1,000 | 6.50s | 6.04s | 2.36s | 0.022s | 0 | 30 | -7.10% | 10.10 min |
| 10,000 | 74.86s | 90.99s | 33.36s | 0.016s | 0 | 30 | +21.56% | 101.52 min |

The pool contains 30 URL occurrences with 10 identical-content groups. Each separate cold-cache check at 100, 1,000, and 10,000 subscribers used exactly 10 mock model requests and 1,000 mock input tokens. The first Review delivery run was cold; subsequent runs were warm and used zero model requests/tokens. Classifier work occurs once before the subscriber loop.

| Subscribers | Review classifier peak Python allocations | Classifier report bytes | Process peak RSS | CPU time |
|---:|---:|---:|---:|---:|
| 100 | 258,619 | 18,342 | 41.5 MiB | 0.70s |
| 1,000 | 221,192 | 16,775 | 42.3 MiB | 6.06s |
| 10,000 | 221,090 | 16,776 | 51.0 MiB | 90.94s |

Classifier allocations and report size depend on the fixed pool and cache state. Process RSS includes the existing subscriber list, rendering, SQLite, and measurement code, and is a cumulative process high-water mark. One local timing sample is sensitive to load; this is not live sender throughput evidence. The delivery-overhead target is checked against each measured Off baseline, excluding the classifier phase.

## Delivery-overhead acceptance remains open

The 10% target **did not pass** on the final timing measurements. The original 10,000-subscriber pair measured +21.56%. A separate reverse-order pair measured Review at 86.36s and Off at 77.18s (+11.90%). The median across the two pairs is +16.65%. Both pairs matched personalized output and delivery counts. Review rendering alone took 31.84s in the reverse-order pair, while the classifier phase was 0.036s.

The subscriber loop contains no classifier operations or mode-dependent changes, so these samples do not establish a causal classifier cost. They also do not satisfy the approved target. Timing variance, system conditions, and the existing delivery/database workload need further measurement before deployment; no throughput improvement is claimed. The reverse-order raw evidence is in `tools/.classifier/validation/crossover/validation.json`. At 0.6-second pacing, the simulated 10,000-recipient run still estimates about 101.5 minutes, without establishing live delivery throughput.

## Classifier scenarios

| Scenario | Model attempts | Cache hits | Actual mock input tokens | Coverage | Local elapsed | Peak Python allocations |
|---|---:|---:|---:|---:|---:|---:|
| cold | 30 | 0 | 3000 | 100% | 0.0609s | 161,855 bytes |
| warm | 0 | 30 | 0 | 100% | 0.0069s | 10,394 bytes |
| changed | 3 | 27 | 300 | 100% | 0.0087s | 25,095 bytes |
| outage | 5 | 0 | 0 | 0% | 0.0263s | 46,437 bytes |

The concurrency benchmark used eight OS processes with separate SQLite connections: 30 competing reservations admitted exactly three requests under a three-request daily ceiling, in 0.1508s. Outage scenarios retained every article; the shared circuit stopped further attempts. These local timings use simulated retry waits, and cannot compare live request strategies.

## Every active source accounted for

All 13 active source configurations were snapshotted read-only. All-source fixtures passed. Live source fetching was explicitly attempted, but the shell environment could not resolve external feed hosts or connect to Hacker News. Zero live articles were available; this provides no fresh classification or source-content accuracy evidence. RSS safety validation reports `unsafe` when DNS resolution fails, so those statuses do not establish that the configured public URLs are intrinsically unsafe.

| Source | Configured limit | Observed fetch status | Articles |
|---|---:|---|---:|
| 9to5Google | 10 | unsafe | 0 |
| ActiveTest | 6 | unsafe | 0 |
| Al Jazeera | 10 | unsafe | 0 |
| Ars Technica | 12 | unsafe | 0 |
| Fintechnews ME | 2 | unsafe | 0 |
| Hacker News | 20 | exception | 0 |
| Inc42 | 10 | unsafe | 0 |
| Lobste.rs | 12 | unsafe | 0 |
| Muslim Tech Wire | 8 | unsafe | 0 |
| Rest of World | 5 | unsafe | 0 |
| TechCrunch | 12 | unsafe | 0 |
| The Verge | 10 | unsafe | 0 |
| Wired | 10 | unsafe | 0 |

`ActiveTest` is a deliberately configured example feed. `9to5Google` is configured as a homepage and needs feed-URL verification when network access is available. No source configuration was changed.

## Completion gates

| Gate | Evidence/status |
|---|---|
| Functional/failure tests | Passed locally: 48 tests |
| Verified Free project and fresh response | Incomplete: user is unsure of tier; shell network is restricted |
| Every source accounted for | 13/13 recorded; live sources unavailable in this environment |
| Human-reviewed holdout accuracy | Incomplete: no reviewed corpus; no live accuracy claims |
| Measured request-strategy selection | Incomplete: individual retained; grouping not enabled by default |
| Warm-cache zero requests | Passed with unchanged synthetic inputs |
| Outage preserves operation | Passed locally; only valid rejection decisions can remove articles |
| 10,000 subscribers, model work independent | Passed for independence, output, and attempts; 10% delivery-overhead target did not pass |
| Local review report | This document plus raw local JSON artifacts |
| Human review before push/deploy | Pending; nothing pushed or deployed |

## Artifacts and remaining work

Raw local evidence is in `tools/.classifier/validation/validation.json`, `scenarios.json`, and `source-audit.json` (Git-ignored). The operation guide documents the exact commands and frozen-corpus schema. The evaluator requires human reviewer attribution, at least 100 tech / 70 non-tech / 30 ambiguous examples, source coverage, a balanced half holdout, and a checksum; synthetic test fixtures do not satisfy that gate.

Next: verify the existing key’s API project is on Free access without active billing; restore source/Gemini network access; collect and human-review real source examples; freeze the corpus; evaluate all three strategies and shuffled/mixed inputs; review held-out false rejections, non-tech rejection rate, real token usage, latency, and capacity limits; resolve the delivery-overhead timing target. Do not change criteria against holdout examples. Preserve a local individual strategy unless grouping meets every approved threshold. A human must review this evidence and the missing live evidence before any push or deployment.
