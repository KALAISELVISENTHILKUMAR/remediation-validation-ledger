"""Verify synthetic remediation receipts, then evaluate milestones and expiry offline."""
import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sys

ID = re.compile(r"lab-[a-z][a-z0-9-]{0,39}")
HEX = re.compile(r"[0-9a-f]{64}")
ROLES = {"reporter", "remediator", "reviewer"}
CONTROLS = {"backup_policy", "review_process", "retention_policy", "configuration_baseline"}
RULES = {"urgent": (3, 7), "high": (7, 14), "medium": (30, 30), "low": (90, 60)}
EVENTS = {"finding_opened", "action_recorded", "retest_passed", "retest_failed"}
LIMIT = 2_000_000


def ensure(ok, explanation):
    if not ok:
        raise ValueError(explanation)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def keys(value, expected, where):
    ensure(isinstance(value, dict) and set(value) == set(expected.split()),
           f"{where}: expected fields {expected}")


def identify(value, where):
    ensure(isinstance(value, str) and ID.fullmatch(value), f"{where}: expected a fictitious lab- ID")
    return value


def in_group(value, group, where):
    ensure(isinstance(value, str) and value in group, f"{where}: unsupported label")


def normalized_date(value):
    ensure(isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value),
           "date must be YYYY-MM-DD")
    return date.fromisoformat(value)


def load(path):
    def unique(pairs):
        out = {}
        for key, value in pairs:
            ensure(key not in out, f"duplicate property: {key}")
            out[key] = value
        return out

    with path.open("rb") as source:
        raw = source.read(LIMIT + 1)
    ensure(len(raw) <= LIMIT, "input exceeds local size ceiling")
    return json.loads(raw, object_pairs_hook=unique)


def header(actors):
    return digest({"schema": 1, "actors": actors, "genesis": "0" * 64})


def seal(actors, raw_records):
    """Wrap pre-existing inert receipt fixtures; does not validate their semantics."""
    records, previous = [], header(actors)
    for sequence, inputs in enumerate(raw_records, 1):
        core = {"sequence": sequence, "previous": previous, "receipt": inputs,
                "receipt_sha256": digest(inputs)}
        previous = digest(core)
        records.append({**core, "sha256": previous})
    return {"schema": 1, "actors": actors, "records": records}, previous


def verify(document, expected):
    ensure(isinstance(expected, str) and HEX.fullmatch(expected), "trusted lowercase SHA-256 head required")
    keys(document, "schema actors records", "ledger")
    ensure(type(document["schema"]) is int and document["schema"] == 1, "unsupported ledger schema")
    actors, records = document["actors"], document["records"]
    ensure(isinstance(actors, dict) and 1 <= len(actors) <= 100, "invalid synthetic role directory")
    for actor, role in actors.items():
        identify(actor, "actor")
        in_group(role, ROLES, "role")
    ensure(isinstance(records, list) and 1 <= len(records) <= 2000, "invalid record count")
    previous = header(actors)
    for index, row in enumerate(records, 1):
        keys(row, "sequence previous receipt receipt_sha256 sha256", "record")
        ensure(type(row["sequence"]) is int and row["sequence"] == index and row["previous"] == previous,
               f"chain linkage mismatch at record {index}")
        ensure(digest(row["receipt"]) == row["receipt_sha256"], f"receipt digest mismatch at record {index}")
        previous = digest({key: row[key] for key in ("sequence", "previous", "receipt", "receipt_sha256")})
        ensure(previous == row["sha256"], f"chain digest mismatch at record {index}")
    ensure(previous == expected, "verified chain does not match the independently pinned head")
    return actors, [row["receipt"] for row in records]


def validate_receipt(receipt):
    ensure(isinstance(receipt, dict), "receipt must be an object")
    kind = receipt.get("kind")
    in_group(kind, EVENTS, "receipt kind")
    required = "id kind actor date finding"
    if kind == "finding_opened":
        required += " control severity"
    elif kind != "action_recorded":
        required += " action_receipt"
    keys(receipt, required, "receipt")
    for field in ("id", "actor", "finding"):
        identify(receipt[field], field)
    if kind == "finding_opened":
        in_group(receipt["control"], CONTROLS, "control")
        in_group(receipt["severity"], RULES, "severity")
    elif kind != "action_recorded":
        identify(receipt["action_receipt"], "action receipt")
    return normalized_date(receipt["date"])


def review(document, expected, as_of):
    directory, receipts = verify(document, expected)
    findings, seen = {}, set()
    last_date = date.min
    for receipt in receipts:
        day = validate_receipt(receipt)
        identifier, actor, finding, kind = (receipt[k] for k in ("id", "actor", "finding", "kind"))
        ensure(identifier not in seen and last_date <= day <= as_of, f"{identifier}: duplicate, future, or out-of-order receipt")
        last_date = day
        seen.add(identifier)
        role = directory.get(actor)
        if kind == "finding_opened":
            ensure(role == "reporter" and finding not in findings, f"{identifier}: only the reporter opens a new finding")
            findings[finding] = {"control": receipt["control"], "severity": receipt["severity"],
                                 "opened": day, "milestone_start": day, "status": "open",
                                 "active_action": None, "last_retest": None,
                                 "evidence": [identifier], "history": [{"status": "open", "receipt": identifier}]}
            continue
        ensure(finding in findings, f"{identifier}: linked finding not previously opened")
        info = findings[finding]
        if kind == "action_recorded":
            ensure(role == "remediator" and info["status"] in ("open", "reopened"),
                   f"{identifier}: action needs a remediator and an open/reopened finding")
            info["active_action"] = {"id": identifier, "actor": actor, "day": day}
            info["status"] = "pending_retest"
        else:
            action = info["active_action"]
            ensure(role == "reviewer" and action and actor != action["actor"]
                   and receipt["action_receipt"] == action["id"],
                   f"{identifier}: retest requires reviewer independence and the active action")
            ensure(info["status"] in ("pending_retest", "verified"), f"{identifier}: retest is out of sequence")
            info["last_retest"] = {"day": day, "id": identifier, "outcome": kind}
            if kind == "retest_failed":
                info["status"] = "reopened"
                info["milestone_start"] = day
                info["active_action"] = None
            else:
                info["status"] = "verified"
        info["evidence"].append(identifier)
        info["history"].append({"status": info["status"], "receipt": identifier})

    summary = []
    for identifier, item in sorted(findings.items()):
        target, freshness = RULES[item["severity"]]
        status = item["status"]
        retest = item["last_retest"]
        verification_age = None
        if status == "verified":
            verification_age = (as_of - retest["day"]).days
            if verification_age > freshness:
                status = "verification_expired"
        age_open = (as_of - item["milestone_start"]).days
        overdue = status in ("open", "reopened", "pending_retest") and age_open > target
        next_step = {"open": "Assign a remediation owner.", "pending_retest": "Arrange an independent retest.",
                     "reopened": "Record a new remediation action before an independent retest.",
                     "verified": "Retain evidence and schedule review within the freshness window.",
                     "verification_expired": "Obtain a fresh independent retest before relying on verification."}[status]
        summary.append({"finding": identifier, "control": item["control"], "severity": item["severity"],
                        "opened": item["opened"].isoformat(), "status": status, "overdue": overdue,
                        "milestone_age_days": age_open, "closure_target_days": target,
                        "verification_age_days": verification_age, "verification_window_days": freshness,
                        "evidence_receipts": item["evidence"], "history": item["history"], "next_step": next_step})
    attention = [r["finding"] for r in summary if r["status"] != "verified"]
    return {"integrity": "verified_against_external_head", "checkpoint": expected, "as_of": as_of.isoformat(),
            "finding_count": len(summary), "requires_attention": attention, "findings": summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--expected-head", required=True)
    args = parser.parse_args()
    try:
        report = review(load(args.snapshot), args.expected_head, normalized_date(args.as_of))
    except (OSError, ValueError) as error:
        print(f"Ledger rejected: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return int(bool(report["requires_attention"]))


if __name__ == "__main__":
    sys.exit(main())
