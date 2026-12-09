# Remediation Validation Ledger

An offline defensive workflow lab. Given sealed, fictional finding, action and retest receipts, review who recorded them, whether a finding was independently verified, and which findings need another action. The fixtures describe only synthetic changes to defensive controls. The software never modifies a control, reproduces a vulnerability, scans a target or connects to a service.

## Run both demonstrations

Python 3.10+ and the standard library. Start in the repository directory. The shell commands below use Bash (on Windows, use WSL or pass the checkpoint text directly with `py -3 ledger.py`).

```bash
python3 -m unittest discover -v
python3 make_demo.py --routine --out routine-run
python3 ledger.py routine-run/ledger.json --as-of 2026-11-02 --expected-head "$(cat routine-run/demo-head.txt)"
python3 make_demo.py --out review-run
python3 ledger.py review-run/ledger.json --as-of 2026-11-10 --expected-head "$(cat review-run/demo-head.txt)"
```

The routine scenario is verified at its freshness boundary and exits **0**. The review scenario exits **1** and reports an expired medium-severity verification plus a previously verified urgent finding that reopened on a failed retest and is overdue. Invalid or integrity-mismatched evidence exits **2** without a report. Output directories must not already exist.

## Milestones and audit

- A reporter opens a synthetic finding; a remediator records an action; an independent reviewer ties each retest to the active action receipt. A failed retest reopens the finding and requires a new action before another retest. Repeated reviews of a verified finding are possible while its action remains active.
- Severity determines closure and verification-freshness windows (lab policy, not an industry standard). The closure target counts unresolved time from opening or most recent reopening. A verified finding becomes stale when verification age exceeds the window; it doesn't silently remain closed. Exactly at the window is still current.
- The report contains state history, receipt IDs, calculated due/expiry indicators, and suggested human follow-up. A passing review says only that the supplied evidence met the model, not that a real control is effective.

## Provenance assumptions

Each receipt has a canonical content hash. Each journal entry binds its sequence, prior entry, receipt and digest. The initial link binds the fictional role registry. Verification requires agreement with the caller's expected head before any status is reported. The co-located fixture checkpoint is convenient only for the demo. In a real review, take the expected head from an independently retained trusted source before evaluating the ledger. A writable journal and checkpoint can both be rewritten; hashes are not signatures, do not authenticate authors, and do not establish completeness. The role directory is static and not evidence of a real person's identity or delegation.

This is an **AI-assisted portfolio lab**. A good hands-on extension is adding windows with effective dates and a test showing why changing a deadline today should not retroactively change what was overdue yesterday.

## Continuous local intake

Supply an independently trusted receipt-chain head and the operator-selected
UTC date cutoff at startup. A valid chain still blocks when remediation needs
attention (including reopened or expired findings). Changing the head requires
a new process. This is not an automatic expiry notifier; the caller chooses
when to evaluate and what date applies. Explain in interviews why authenticated
provenance and evidence freshness are separate controls.

Synthetic smoke demo:
```sh
python3 demo_stream.py
```

For CI, send one UTF-8 JSON Lines record per check with exactly
{"request_id":"build-1","model":{...}}. The model is the existing JSON
document accepted by the file CLI (a health observation for GitOps). Use
1–64 ASCII letters, numbers, dots, underscores or hyphens for the request ID.
The record limit is 128 KiB including the newline. The process emits and flushes
one JSON decision per record: pass, block, or invalid. Valid results include a
canonical model SHA-256 for correlation, not a signature. Invalid or oversized
records do not terminate the process. At EOF the exit is 2 for invalid or
empty, 1 for any block and no invalid, otherwise 0. Do not wait for EOF to consume
the response; read stdout continuously, with a caller-owned timeout.

Run the complete suite with python3 -m unittest discover -v.
Use disposable, sanitized local inputs; there are no external connectors.
