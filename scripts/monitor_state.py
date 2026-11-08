#!/usr/bin/env python3
"""Run the checker safely and retain a small, durable availability history."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


EVENT_START = datetime(2026, 11, 14, 2, 0, tzinfo=timezone.utc)
EVENT_URL = "https://www.eticket.gt/paso1a.aspx?idevento=8542"
STATUSES = {"available", "sold_out", "unknown", "ended"}
HISTORY_LIMIT = 50


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
        temporary = stream.name
    os.replace(temporary, path)


def snapshot(status, reason, now):
    return {
        "schema_version": 1,
        "event_id": 8542,
        "event_name": "MARTIN GARRIX",
        "url": EVENT_URL,
        "target_section": "DANCEFLOOR",
        "checked_at": now.isoformat().replace("+00:00", "Z"),
        "status": status,
        "sections": [],
        "reason": reason,
    }


def validate_snapshot(value):
    if not isinstance(value, dict):
        raise ValueError("Status must be an object")
    if value.get("event_id") != 8542 or value.get("target_section") != "DANCEFLOOR":
        raise ValueError("Status belongs to a different event or section")
    if value.get("status") not in STATUSES:
        raise ValueError("Unrecognized availability status")
    checked_at = datetime.fromisoformat(value["checked_at"].replace("Z", "+00:00"))
    if checked_at.tzinfo is None:
        raise ValueError("Status timestamp must include a timezone")


def run_check(output, now=None):
    now = now or datetime.now(timezone.utc)
    if now >= EVENT_START:
        result = snapshot("ended", "The event has started; scheduled monitoring is complete.", now)
    else:
        checker = Path(__file__).resolve().parent.parent / "monitor.py"
        try:
            process = subprocess.run(
                [sys.executable, str(checker), "--output", str(output)],
                capture_output=True, text=True, timeout=120, check=False,
            )
            # Read this invocation's stdout, never a potentially stale output file.
            result = json.loads(process.stdout)
            validate_snapshot(result)
            if process.returncode not in {0, 2}:
                raise ValueError("Checker returned an unexpected exit code")
            if process.returncode == 2 and result["status"] != "unknown":
                raise ValueError("Checker exit code disagrees with availability")
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
            result = snapshot("unknown", "The checker did not produce a valid result; inspect the workflow.", now)
    write_json(output, result)
    return result


def merge_state(current, previous=None):
    validate_snapshot(current)
    current = {key: value for key, value in current.items()
               if key not in {"last_known", "last_available", "changes"}}
    previous = previous or {}
    if previous:
        validate_snapshot(previous)
    changes = list(previous.get("changes", []))
    if previous.get("status") != current["status"]:
        changes.append(current.copy())
    known = current if current["status"] in {"available", "sold_out"} else previous.get("last_known")
    available = current if current["status"] == "available" else previous.get("last_available")
    return {
        **current,
        "last_known": known,
        "last_available": available,
        "changes": changes[-HISTORY_LIMIT:],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    check = subparsers.add_parser("check")
    check.add_argument("--output", type=Path, required=True)
    merge = subparsers.add_parser("merge")
    merge.add_argument("--snapshot", type=Path, required=True)
    merge.add_argument("--previous", type=Path, required=True)
    merge.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "check":
        result = run_check(args.output)
        github_output = os.environ.get("GITHUB_OUTPUT")
        if github_output:
            with open(github_output, "a") as stream:
                stream.write("status=" + result["status"] + "\n")
                stream.write("ended=" + str(result["status"] == "ended").lower() + "\n")
        # Unknown results are persisted before the workflow marks the run failed.
        print(json.dumps(result, indent=2))
    else:
        current = json.loads(args.snapshot.read_text())
        previous = json.loads(args.previous.read_text()) if args.previous.exists() else None
        result = merge_state(current, previous)
        write_json(args.output, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
