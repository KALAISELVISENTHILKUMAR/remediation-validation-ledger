"""Generate deterministic sealed receipts for synthetic defensive milestones."""
import argparse
from pathlib import Path
import sys

from ledger import canonical, seal

ACTORS = {"lab-reporter": "reporter", "lab-remediator": "remediator", "lab-reviewer": "reviewer"}


def event(id, kind, date, finding, actor, **extra):
    return {"id": "lab-" + id, "kind": kind, "date": date, "finding": "lab-" + finding,
            "actor": "lab-" + actor, **extra}


def fixture(routine=False):
    rows = [
        event("a-open", "finding_opened", "2026-10-01", "baseline", "reporter",
              control="configuration_baseline", severity="medium"),
        event("a-action", "action_recorded", "2026-10-02", "baseline", "remediator"),
        event("a-pass", "retest_passed", "2026-10-03", "baseline", "reviewer", action_receipt="lab-a-action"),
    ]
    if not routine:
        rows.extend([
            event("b-open", "finding_opened", "2026-10-25", "retention", "reporter",
                  control="retention_policy", severity="urgent"),
            event("b-action", "action_recorded", "2026-10-27", "retention", "remediator"),
            event("b-pass", "retest_passed", "2026-10-28", "retention", "reviewer", action_receipt="lab-b-action"),
            event("b-fail", "retest_failed", "2026-11-01", "retention", "reviewer", action_receipt="lab-b-action"),
        ])
    return seal(ACTORS, rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--routine", action="store_true")
    args = parser.parse_args()
    try:
        journal, head = fixture(args.routine)
        args.out.mkdir(mode=0o700)
        (args.out / "ledger.json").write_bytes(canonical(journal) + b"\n")
        (args.out / "demo-head.txt").write_text(head + "\n", encoding="ascii")
    except (OSError, ValueError) as error:
        print(f"Demo setup failed: {error}", file=sys.stderr)
        return 2
    print(head)
    return 0


if __name__ == "__main__":
    sys.exit(main())
