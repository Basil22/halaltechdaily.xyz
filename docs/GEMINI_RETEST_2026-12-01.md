# Classifier retest — 1 December 2026

Fresh local validation completed. No real newsletters, Telegram messages, or live Gemini API calls were sent. Free access remains unverified. No push or deployment occurred. Previous evidence was preserved.

## Functional results

- 21 classifier tests passed.
- 27 integration/evaluation tests passed.
- Python compilation and Git whitespace checks passed.
- Warm-cache scenario: 30/30 cache hits, zero remote requests.
- Changed-content scenario: three remote mock requests for three changed articles.
- Outage scenario: all 30 articles retained.
- Eight-process quota test: exactly three of 30 reservations admitted under a three-request daily ceiling.

## Actual pipeline with synthetic subscribers

All delivery-attempt counts matched subscriber counts. Personalized Off/Review output digests matched. Preferences and 0.6-second pacing checks passed. Model responses and senders were recording fakes.

| Subscribers | Off processing | Review processing | Review classifier phase | Review model calls | Review cache hits | Delivery overhead | Estimated Review time including pacing |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 | 0.543s | 0.651s | 0.041s | 10 | 20 | +19.81% | 1.01 min |
| 1,000 | 4.913s | 4.899s | 0.015s | 0 | 30 | -0.30% | 10.08 min |
| 10,000 | 56.040s | 53.977s | 0.020s | 0 | 30 | -3.68% | 100.90 min |

The same 30 article occurrences contain 10 distinct content groups. Each separate cold-cache check used 10 mock requests and 1,000 mock input tokens regardless of subscriber count. Subsequent warm delivery runs made zero model requests. These are local processing measurements, not live email throughput.

The 10% overhead gate remains unpassed across all tested sizes: the current pair exceeded it at 100 subscribers. The 10,000-subscriber pair was below the target this time, while earlier pairs exceeded it. Timing varies across runs; a production-hardware measurement is still required.

## Fresh source and rate-limit checks

All 13 active source configurations were accounted for. Fresh feed attempts failed DNS resolution or connection establishment. No source returned a live HTTP 429. No Gemini HTTP status was observed because live Gemini calls were intentionally disabled. Automated 429 cases use simulated responses, and passed.

| Source | Fetch status | Error | Articles |
|---|---|---|---:|
| 9to5Google | unsafe | DNS safety validation could not complete | 0 |
| ActiveTest | unsafe | DNS safety validation could not complete | 0 |
| Al Jazeera | unsafe | DNS safety validation could not complete | 0 |
| Ars Technica | unsafe | DNS safety validation could not complete | 0 |
| Fintechnews ME | unsafe | DNS safety validation could not complete | 0 |
| Hacker News | exception | ConnectionError | 0 |
| Inc42 | unsafe | DNS safety validation could not complete | 0 |
| Lobste.rs | unsafe | DNS safety validation could not complete | 0 |
| Muslim Tech Wire | unsafe | DNS safety validation could not complete | 0 |
| Rest of World | unsafe | DNS safety validation could not complete | 0 |
| TechCrunch | unsafe | DNS safety validation could not complete | 0 |
| The Verge | unsafe | DNS safety validation could not complete | 0 |
| Wired | unsafe | DNS safety validation could not complete | 0 |

RSS `unsafe` statuses here reflect the existing URL safety check failing DNS resolution; they do not establish that the configured public URLs are intrinsically unsafe. The feed audit intentionally disables Gemini even if an existing API key is configured.

## Remaining gates and next step

1. Identify the API project associated with the existing Gemini key and verify Free access without active billing.
2. Restore source/API network access and obtain fresh valid Gemini responses.
3. Collect and human-review the approved 200-example minimum corpus, freeze the half holdout, and evaluate all three request strategies.
4. Resolve timing acceptance on the deployment environment, then review evidence before any push/deployment.

Raw evidence: `tools/.classifier/validation/retest-2026-12-01/validation.json`, `scenarios.json`, and `environment.json`. The runtime was Python 3.14.4 on Linux x86_64 with SQLite 3.46.1.

## Follow-up connection diagnosis

Low-level checks subsequently confirmed that this agent execution environment blocks creation of both TCP and UDP sockets (`PermissionError`, errno 1). The earlier resolver errors therefore cannot be used to diagnose an invalid API key or a general WSL DNS defect. No Google authentication response or live 429 was received.

Added `tools/check_gemini_connection.py` for use in a normal terminal with networking permitted. Five isolated tests passed for permission/DNS failures, accepted/rejected authentication, rate limits, and secret redaction. Running the check here correctly reports `network_permission_denied` without sending the key or performing classifications. No system DNS settings, API mode, or billing settings were changed.
