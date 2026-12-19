# Frozen MMLU panel audit

The [570 IDs](../src/mmlu/parity-ids.txt) are identical in all three rounds. The original
November 27, 2026 comparison had 559, 570 and 565 scored pairs. The 554-task
intersection is retired. On December 18 we kept all 3,403 returned responses,
including wrong answers and malformed text, and recovered only the 17 slots without
a response. This is a mixed-date measurement. The model revision and request bytes
were held fixed. The provider may have processed a timed-out request remotely.

| Round | Missing pairs | Missing original | Missing Harbor | Last recorded condition per missing request |
| --- | ---: | ---: | ---: | --- |
| 1 | 11 | 5 | 6 | 7 URL errors, 3 timeouts, 1 interrupted in-flight request |
| 2 | 0 | 0 | 0 | None |
| 3 | 5 | 3 | 3 | 3 timeouts, 3 HTTP 403 responses |

Both requests for `mmlu-test-high-school-us-history-00147` failed in round 3.
The interrupted Harbor request for `mmlu-test-business-ethics-00069` remained
in flight in the paused source journal. No completion was recorded. The logs
do not establish the provider-side cause of the 403s or the interrupted request.
Recovery used the primary gateway with the same dated model and prompt hashes.

- [Inference log](inference.csv) contains one row per round, task and side.
  `prior_events=done` denotes an unchanged response. Other values record the
  original gap and any additional recovery errors in order. One redirect was
  declined and one transport timeout required another attempt. The log retains
  JSON-encoded text, finish reason, reward, SHA-256 of the request body and
  response ID digest. Provider identifiers and credentials are omitted.
  The USD estimate uses recorded token usage and rates of $0.40, $0.10 and
  $1.60 per million uncached input, cached input and output tokens respectively.
  Requests without usage receipts are excluded from cost.
- [Native receipts](native.csv) index each Harbor replay by trial UUID and
  SHA-256 of its result JSON. The 1,694 prior trials were retained. The 16
  recovered pairs used native Harbor 0.27.0 on Podman. Replay writes the
  independently generated Harbor answer to the answer file. It performs no
  inference. Full provider payloads and container logs remain private.

Run `uv run --project src/mmlu --locked python -m unittest discover -s src/mmlu/tests`
from the repository root to check coverage, response uniqueness, trial joins and
reported statistics. This checks the published extracts. It does not contact
the model or rerun containers.
