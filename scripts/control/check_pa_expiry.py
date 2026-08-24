#!/usr/bin/env python3
"""Expiry sweep over phase-authorization records (COSST 2026-08-24 remediation).

The path wall already denies any USE of an expired authorization
(AUTHORIZATION_EXPIRED), but nothing failed CI while a live (non-revoked)
record sat past its expiry — four such records accumulated (PA-0001,
PA-0002, PA-0018, PA-0029). This gate closes that hygiene gap: it fails
whenever a live record is past expiry and no closure record retires it.

A record is retired, and therefore exempt, in exactly two ways:
- in-file: supersession.revoked is true (the wall's own flip mechanism); or
- by a closure record in docs/project-control/authorization-closures/
  (new-file closures exist because the wall permits the in-file flip only
  inside a same-issue bootstrap PR; a sweep across closed issues cannot
  ride it). Closure records grant and remove no authority — the wall never
  consults them.

Closure-record hygiene is enforced fail-closed: filename must equal
<closure_id>.json, the target must exist, the supersession block must name
the target with revoked=true and string revocation_evidence, evidence_id
must be present, and a closure may target only a record that is expired or
already revoked (retiring an in-force record must ride the wall's flip).

Expiry comparison mirrors the wall exactly: a record is past expiry when
today > expiry (ISO dates compare lexically); PA_TODAY overrides today for
deterministic testing, as in check_phase_authorization.py.

Exit 0 = PASS, exit 1 = violations found, exit 2 = environment failure.
"""
import datetime
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PA_DIR = ROOT / "docs/project-control/authorizations"
CLOSURE_DIR = ROOT / "docs/project-control/authorization-closures"

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (json.JSONDecodeError, UnicodeDecodeError) as err:
        return None, str(err)


def load_closures(failures):
    """Return {target_authorization_id: closure_path_name}, validating shape."""
    closures = {}
    if not CLOSURE_DIR.is_dir():
        return closures
    for path in sorted(CLOSURE_DIR.glob("*.json")):
        record, err = load_json(path)
        if record is None:
            failures.append(f"UNPARSEABLE_CLOSURE: {path.name} ({err})")
            continue
        closure_id = record.get("closure_id")
        target = record.get("closes_authorization_id")
        supersession = record.get("supersession") or {}
        if path.name != f"{closure_id}.json":
            failures.append(f"CLOSURE_FILENAME_MISMATCH: {path.name} vs closure_id {closure_id!r}")
            continue
        if not isinstance(target, str) or not target:
            failures.append(f"CLOSURE_TARGET_MISSING: {path.name} has no closes_authorization_id")
            continue
        if target not in (supersession.get("supersedes") or []):
            failures.append(f"CLOSURE_SUPERSEDES_MISMATCH: {path.name} supersession.supersedes must list {target}")
            continue
        if supersession.get("revoked") is not True:
            failures.append(f"CLOSURE_NOT_REVOKING: {path.name} supersession.revoked must be true")
            continue
        if not isinstance(supersession.get("revocation_evidence"), str) or not supersession["revocation_evidence"].strip():
            failures.append(f"CLOSURE_EVIDENCE_INVALID: {path.name} revocation_evidence must be a non-empty string")
            continue
        if not isinstance(record.get("evidence_id"), str) or not record["evidence_id"].strip():
            failures.append(f"CLOSURE_EVIDENCE_ID_MISSING: {path.name}")
            continue
        if target in closures:
            failures.append(f"CLOSURE_DUPLICATE_TARGET: {target} closed by both {closures[target]} and {path.name}")
            continue
        closures[target] = path.name
    return closures


def main():
    if not PA_DIR.is_dir():
        print(json.dumps({"result": "ENVIRONMENT_FAILURE",
                          "error": f"authorization directory missing: {PA_DIR}"}))
        return 2

    today = os.getenv("PA_TODAY", "") or datetime.date.today().isoformat()
    if not ISO_DATE.fullmatch(today):
        print(json.dumps({"result": "ENVIRONMENT_FAILURE",
                          "error": f"PA_TODAY is not an ISO date: {today!r}"}))
        return 2

    failures = []
    closures = load_closures(failures)

    records = {}
    live_expired = []
    scanned = 0
    for path in sorted(PA_DIR.glob("PA-*.json")):
        record, err = load_json(path)
        if record is None:
            failures.append(f"UNPARSEABLE_AUTHORIZATION: {path.name} ({err})")
            continue
        scanned += 1
        pa_id = record.get("authorization_id")
        if path.name != f"{pa_id}.json":
            failures.append(f"AUTHORIZATION_FILENAME_MISMATCH: {path.name} vs authorization_id {pa_id!r}")
            continue
        expiry = record.get("expiry")
        if not isinstance(expiry, str) or not ISO_DATE.fullmatch(expiry):
            failures.append(f"EXPIRY_INVALID: {path.name} expiry {expiry!r} is not an ISO date")
            continue
        revoked = bool((record.get("supersession") or {}).get("revoked", False))
        records[pa_id] = {"expiry": expiry, "revoked": revoked}
        if revoked:
            continue
        if today > expiry:
            if pa_id in closures:
                continue
            live_expired.append(pa_id)
            failures.append(
                f"EXPIRED_LIVE_AUTHORIZATION: {pa_id} (expiry {expiry}, revoked=false, no closure record) — "
                f"retire it with a closure record in docs/project-control/authorization-closures/ or re-issue")

    for target, name in sorted(closures.items()):
        info = records.get(target)
        if info is None:
            failures.append(f"CLOSURE_DANGLING_TARGET: {name} closes unknown record {target}")
        elif not info["revoked"] and today <= info["expiry"]:
            failures.append(
                f"CLOSURE_OF_IN_FORCE_AUTHORIZATION: {name} targets {target} "
                f"(expiry {info['expiry']}, revoked=false) — in-force records must be retired via the wall's supersession flip")

    if failures:
        print(json.dumps({"result": "FAIL", "today": today, "failures": failures}, indent=2))
        return 1

    print(json.dumps({
        "result": "PASS",
        "today": today,
        "records_scanned": scanned,
        "closure_records": len(closures),
        "closed_by_closure_record": sorted(closures.keys()),
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
