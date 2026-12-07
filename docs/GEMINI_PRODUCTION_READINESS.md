# Gemini production readiness — 1 December 2026

The integration now works against the real Gemini Decision API. The saved key authenticated from the user's ordinary WSL terminal, the user confirmed its project is on Free access without active billing, and two uncached Decision requests returned the expected actions. The software fixture received P(tech)=0.9726; the football fixture received P(tech)=0.0163. Actual input usage was 518 tokens. The agent execution environment still forbids network sockets, so live runs were launched by the user in a normal terminal and their saved artifacts were inspected in the shared workspace. No sandbox restriction was bypassed.

No production code, database, scheduler, or delivery setting has been changed. No real newsletter or Telegram message was sent. The current work must be reviewed before any push or deployment.

## Verified evidence

- The functional suite has 62 passing tests: 21 classifier, 31 integration/evaluation, seven connection/smoke, and three configuration/source-migration/acceptance-gate tests.
- The first real-source audit classified all 111 fetched articles, with zero API failures, fallbacks, retries, or circuit trips. It returned 71 tech, 26 non-tech, and 14 uncertain decisions. These predictions are not human ground truth. A replay with remote calls disabled used 111 cache hits and zero requests.
- The corrected source snapshot produced 121 article decisions across all 12 real sources, with zero model failures. It used 97 cached results and 24 fresh requests; content changes, including changing Hacker News summaries, correctly invalidate cache inputs. A second replay used 121 cache hits and zero requests. Only the synthetic `ActiveTest` source remained unavailable.
- The 9to5Google URL was corrected to `https://9to5google.com/feed/` in an isolated source-only test database. That feed returned articles successfully. The original local database and production database were not modified.
- Three paired trials at each of 100, 1,000, and 10,000 synthetic subscribers passed the local functional and delivery-overhead gates. Mode order alternated. Median Review overhead was -0.57%, +2.03%, and -7.02%, respectively. Negative samples reflect local measurement variation, not an asserted classifier speedup. Classifier work is excluded from these delivery-phase comparisons and still occurs once before subscriber processing.
- All paired personalized HTML digests matched; all delivery-attempt counts matched; cache/model work stayed independent of subscriber count. Every separate cold-pool check used 10 mock requests and 1,000 mock tokens for the fixed pool. Warm runs made zero requests. Existing 0.6-second pacing was checked and preserved.
- Fault tests verify retained articles on unavailable/uncertain decisions, source and storage failures, quota coordination, retries and provider pauses, and concurrent reservations. No live 429 was observed; 429 behavior is verified with controlled simulated responses.

The latest raw evidence is under `tools/.classifier/validation/hardening-2026-12-01/`. It includes `live-smoke.json`, `source-audit-summary.json`, `corrected-source-audit.json`, warm-replay results, and `validation.json`. Completed live source reports are uniquely named `tools/.classifier/shadow-*/` directories. All these local artifacts are ignored by Git.

## Fixes made during hardening

Web, cron, and standalone tools now resolve classifier settings from environment variables followed by the same local env files. Environment overrides retain precedence. This fixes a direct CLI invocation silently ignoring `GEMINI_FREE_ACCESS_VERIFIED` or custom ceilings in `.env`. All real tools now use the configured shared cache/quota store even when their report output directories differ.

Owned HTTP sessions are closed without closing caller-owned sessions. SQLite indexes support quota and cache-expiry queries. Cached input can be reused for matching content under a new URL regardless of input order, while retaining the original decision timestamp. A usage-counter write failure retains both the conservative reservation and a valid model answer. Corrupt report schemas are skipped in favor of the last valid completed report.

The capacity runner defaults to three alternating paired trials, compares median processing times, records an explicit pass/fail performance result, and exits nonzero when the 10% gate fails. It no longer reports success merely because delivery counts match. The accuracy evaluator shares the same quota store, rejects duplicate URLs and duplicate model inputs before freezing, publishes a unique completed evaluation directory atomically, and exits nonzero when the accuracy target fails. Shared content occurrences can be represented once with `additional_sources` metadata.

## Required before production

1. **Independent human-reviewed accuracy.** A draft containing 120 distinct real article candidates is prepared at `tools/.classifier/validation/hardening-2026-12-01/human-review-draft.json`. It has no assigned labels or reviewer; model predictions were deliberately omitted. Add enough distinct examples to reach at least 100 tech, 70 non-tech, and 30 ambiguous examples, assign human labels, and identify the reviewer/date. Include every source's examples and explicitly identified unavailable sources. Freeze the corpus, reserve half as holdout, and do not tune against it. Require zero tech false rejections, at least 90% rejection of clear non-tech holdout articles, and retention of ambiguous holdout articles. The successful two-fixture smoke test and 121 model predictions do not satisfy this gate.
2. **Measured strategy evaluation.** Run individual, five-question, and ten-question strategies on the identical frozen corpus and shuffled orders. Use actual tokens and latency. Individual remains the default unless grouping meets every approved accuracy, agreement, time, and token threshold. Incomplete or quota-limited runs fail the evaluation gate. Preserve the corpus checksum and completed reports.
3. **Deployment-host validation with isolation.** Use a separate checkout, synthetic subscriber database, recording senders, and separate preview/send-state/report paths on a host matching the EC2 runtime and resource limits. Do not use the current `staging.sh`: its documented workflow shares production `.env` and database state. Run the same functional checks, three-trial 10,000-subscriber capacity test, and a live API smoke test with the server's intended credentials. Verify all production workers and cron processes will read the same verified key, limits, and writable shared `CLASSIFIER_DIR`. Test file permissions, SQLite reservations, atomic report renames, free space, feed access, TLS, and report download permissions as the actual service user. Match and record Python/dependency versions; pin the reviewed release environment. Local WSL timing is not EC2 or live Resend throughput evidence.
4. **Source configuration and release review.** A guarded, idempotent SQL proposal is prepared at `tools/classifier_source_fixes.sql`: change only the known 9to5Google homepage URL and disable only the known synthetic ActiveTest URL. It has been tested against fixtures and has not been applied to the original local or production database. Review the real production source snapshot and apply only applicable changes during the approved release. Inspect model rejections, source coverage, cache reuse, fallback reasons, request/token totals, and preparation time before approving any push/deploy.

## Controlled release after those gates pass

Back up the production database and record the previous deployed revision and mode. Keep the current cron schedule and delivery pacing. Configure the verified project's key through the server's existing secret environment, confirm that web and cron load the same configuration, and create the shared cache/report directory with service-user ownership. No code enables billing or substitutes a model.

Deploy with Gemini mode **Off** first and verify ordinary website, preview, personalization, and scheduled newsletter behavior. After the approved review, switch to **Review** for several scheduled editions and inspect fresh authenticated model responses, full source accounting, cache reuse between regional runs, and completed delivery counts. Review removes no articles because of Gemini. Switch to **Filter** only after the held-out accuracy evidence and observed Review editions are accepted.

Monitor latest report timestamp and health, valid classification coverage, fallback causes, token/request usage, rejection rates by source, preparation duration, and send-attempt/frequency counts. An old report must not be mistaken for a successful new run. Provider failures must keep affected articles. If behavior regresses, switch mode to Off for subsequent preparations; revert the deployed revision if necessary. An already-running preparation keeps the mode it snapshotted at startup. Do not restart an active sender without checking existing per-subscriber send records and the region send marker to avoid duplicate deliveries.

A simulated 10,000-recipient run includes 100 minutes of configured pacing plus local preparation/rendering. It cannot establish live Resend throughput or guarantee a two-hour delivery window.

## Commands

```sh
python3 tools/test_topic_classifier.py -q
python3 tools/test_classifier_integration.py -q
python3 tools/test_gemini_connection.py -q
python3 tools/test_classifier_settings.py -q
python3 tools/validate_classifier.py --trials 3
```

From a terminal with permitted network access:

```sh
python3 tools/check_gemini_connection.py --decision-smoke --output tools/.classifier/live-smoke.json
python3 tools/run_classifier_test.py
```

Once the review packet is complete and labeled:

```sh
python3 tools/evaluate_classifier.py reviewed.json --freeze frozen.json
python3 tools/evaluate_classifier.py frozen.json
```

The readiness state is **live integration verified; local functional and capacity gates passed; human-reviewed accuracy and deployment-host gates still open**.
