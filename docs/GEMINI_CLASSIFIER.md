# Local Gemini article filtering

The newsletter, preview, and sample generators use `pipeline.prepare_articles` once before subscriber processing. The default mode is **Off**. No production setting was changed, and this implementation has not been pushed or deployed.

## Controls and operation

Admins can set Off, Review, or Filter in Configuration. Moderators can read status and download reports; viewers cannot. Settings mutations use the existing origin check. The authenticated endpoints are `/api/admin/classifier/status` and `/api/admin/classifier/report.csv`.

Review classifies and reports without removing articles because of Gemini. Filter rejects only valid probabilities at or below 0.15. Probabilities at or above 0.50 are tech; intermediate probabilities are uncertain and kept. Missing, invalid, blocked, timed-out, or quota-limited answers are unavailable and kept. Probability and returned confidence are recorded separately; confidence does not change the approved initial probability thresholds.

Every source in the active snapshot has a report row, including empty, failed, and test feeds. Raw entries within each source's fetch limit are reported before age and halal exclusions. Missing titles or URLs are invalid input. Article result, Gemini action, delivery selection, and other exclusions are separate fields. Subscriber preferences are applied later by the existing edition builder and are not copied into classifier reports.

Reports and cache default to `tools/.classifier/`; `CLASSIFIER_DIR` redirects both. Cache keys include normalized URL, bounded normalized title/summary, model, and criteria version. Identical uncached content is evaluated once per preparation and mapped to its URL/source occurrences. Valid decisions expire after 30 days; failures are never cached. Old v1 cache records are not reused because they lack content fingerprints. The same storage is shared by newsletter, preview, sample, and regional runs. Completed JSON reports have unique run IDs and atomic renames, and expire after 30 days. CSV output quotes spreadsheet formulas.

The current production source cap (six) and pool cap (40), category selection, subscriber preferences, cadence, and 0.6-second delivery pacing remain in effect. When valid Filter rejections exist, source/topic flags are applied before filling slots so replacements remain eligible. Off, Review, and complete-outage runs preserve the existing post-selection flag behavior. Full rejection of the eligible pool skips delivery.

## Free access verification

The presence of a key or a Google Pro subscription does not verify an API project's billing tier. Check the project associated with the existing key in [AI Studio's API keys](https://aistudio.google.com/api-keys), its [active limits](https://aistudio.google.com/rate-limit), and its billing status. Record the project ID, Free tier, and absence of active billing in the local review evidence before setting `GEMINI_FREE_ACCESS_VERIFIED=1`. This variable records an operator verification; application code cannot independently establish the billing state from an API key. No code enables billing, upgrades tiers, or substitutes another model.

The client uses only `gemini-decision-1` at the Decisions REST endpoint. It sends public, bounded title/summary metadata, never subscriber records or source reputation. It requires both a configured key and verified free access for remote calls. Defaults are 180 RPM, 45,000 input TPM, 9,000 daily requests, three attempts, a 20-second request timeout, and a 300-second classification budget. Environment variables in `.env.example` configure the ceilings. Request and conservative token reservations are atomic across processes using the same storage. Actual returned usage replaces token reservations when available.

Provider pauses override local counters. `Retry-After` is honored without truncation; a wait exceeding the remaining budget immediately retains affected articles. Authentication and invalid-request/model failures stop further requests in the run. Repeated transient failures open a shared circuit; structured daily quota exhaustion pauses until midnight Pacific time. Unrelated clients using the same Google project cannot be measured by this application's counters.

Storage locks, corruption, and report write failures must not interrupt preparation. If shared quota storage is unavailable, remote calls are disabled rather than sent without reservations. A report write failure may leave the previous completed report visible; inspect its timestamp.

## Reproduce local validation

Run from the repository root with the existing Python dependencies:

```sh
python3 tools/test_topic_classifier.py -q
python3 tools/test_classifier_integration.py -q
python3 tools/benchmark_classifier.py
python3 tools/validate_classifier.py
```

The integration tests and capacity runner create temporary databases, synthetic `example.test` subscribers, separate preview/send-state/cache/report paths, and recording delivery fakes. External requests are blocked. Archive writes use the isolated database. The capacity runner executes the actual pipeline and edition rendering for 100, 1,000, and 10,000 subscribers, checks tokens/preferences and recorded send counts, compares Off/Review HTML digests, and records processing, rendering, CPU, classifier allocations, cache hits, and estimated duration with pacing. Sender fakes do not retain rendered email bodies. No staging script is used.

`validate_classifier.py --fetch-sources` explicitly permits feed GETs for the read-only local source snapshot. Gemini POSTs remain forbidden in that phase. The source DB defaults to `subscribers.local.db` and is only read for public source configuration. Pass `--source-db` to choose another local snapshot. Outputs go to `tools/.classifier/validation/validation.json`; scenario measurements go to `scenarios.json`. These artifacts are ignored by Git. Use `--review-first --sizes 10000 --out tools/.classifier/validation/crossover` for a reversed-order timing pair. Timing is local and varies with system load; mock senders cannot establish Resend throughput or guarantee a two-hour delivery window.

## Human-reviewed accuracy and strategy evaluation

Live accuracy gates remain incomplete until a reviewed corpus and verified Free project exist. Mock labels, cached historical decisions, and synthetic fixtures cannot meet them.

Create a JSON review packet containing:

```json
{
  "reviewer": "Human reviewer and review date",
  "source_snapshot": [{"name": "Example Source", "url": "https://example.test/feed", "fetch_limit": 10}],
  "unavailable_sources": [{"source": "Unavailable Source", "reason": "Observed feed failure"}],
  "articles": [{"title": "Reviewed title", "url": "https://example.test/story", "summary": "Feed summary", "source": "Example Source", "label": "tech"}]
}
```

Include at least 100 tech, 70 non-tech, and 30 ambiguous articles, examples from every source supplying articles, and reasoned unavailable-source fixtures. `tech`, `non-tech`, and `ambiguous` are the allowed labels. Freeze it once:

```sh
python3 tools/evaluate_classifier.py reviewed.json --freeze frozen.json
```

The tool requires reviewer attribution, validates source coverage and minimum counts, assigns half of each label to the holdout set, and records a checksum and criteria version. It refuses to overwrite an existing frozen file. Do not tune against holdout examples.

After Free access is verified, evaluate:

```sh
python3 tools/evaluate_classifier.py frozen.json
```

This uses the same frozen inputs for individual, five-question, and ten-question requests, with a second shuffled-order run for each. Reports include per-source and split metrics, errors, latency percentiles, attempts, actual tokens, coverage, and every decision. Shared quota reservations coordinate all strategies. Rate exhaustion can leave evaluation incomplete; rerun on another day only as needed. Preserve completed measurements and corpus checksums.

Individual remains the default unless grouping introduces no additional tech false rejection, achieves at least 98% action agreement including shuffled order, reduces elapsed time at least 20%, and increases actual input tokens per article no more than 10%. All compared requests must have valid answers and reported usage. Choose the faster qualifying group, using fewer tokens for times within 5%. Filter acceptance requires zero tech false rejections, at least 90% rejection of clear non-tech, and retention of ambiguous holdout examples. Report the sample sizes and limits of this evidence. The evaluator does not change application settings.

Do not push or deploy until the approved plan's connectivity, source coverage, held-out accuracy, measured strategy selection, cache/outage, capacity, and human-review gates pass. Current local evidence is summarized in `GEMINI_LOCAL_REVIEW.md`.

Fresh retest results from 1 December 2026 are in [GEMINI_RETEST_2026-12-01.md](GEMINI_RETEST_2026-12-01.md).

## Connection diagnosis without classification

Run `python3 tools/check_gemini_connection.py` from a normal terminal in the repository root. It reads the existing key from environment/.env, checks socket permission and DNS, and calls only Google's model-list metadata endpoint. It does not generate content, write newsletter state, or send messages. Successful model-list authentication does not verify Free access or Decision API availability.

The tool reports `network_permission_denied`, `dns_failed`, `connection_failed`, `request_rejected`, `rate_limited`, or `authenticated` separately. It omits keys, raw exception text, and provider response bodies. Exit status 0 means authenticated; status 2 means the check could not confirm authentication. Test it without network access using `python3 tools/test_gemini_connection.py -q`.

On 1 December, this agent execution environment denied creation of both TCP and UDP sockets with `PermissionError` / errno 1 (`Operation not permitted`). That prevents DNS/network requests before Google's servers can evaluate the key. Changing the key or application DNS code cannot remove that execution restriction. A terminal or session with permitted networking is required to complete the check. The observed failures do not establish that the user's ordinary WSL networking is broken.

Live verification and the remaining production gates are recorded in [GEMINI_PRODUCTION_READINESS.md](GEMINI_PRODUCTION_READINESS.md). The capacity runner now defaults to three alternating trials and exits nonzero when the median overhead gate fails. The accuracy evaluator also fails incomplete or unsuccessful runs and saves each completed evaluation in a unique directory.
