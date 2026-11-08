#!/usr/bin/env python3
"""Send deduplicated Dancefloor alerts through Gmail SMTP over TLS."""

import argparse
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime
import hashlib
import json
import os
from pathlib import Path
import smtplib
import ssl
import tempfile


EVENT_START = datetime(2026, 11, 14, 2, 0, tzinfo=timezone.utc)
EVENT_URL = "https://www.eticket.gt/paso1a.aspx?idevento=8542"


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include timezone")
    return parsed


def write_state(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = stream.name
            json.dump(value, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def explicit_status(record):
    if record.get("event_id") != 8542 or record.get("target_section") != "DANCEFLOOR":
        return None
    status = record.get("status")
    sections = record.get("sections")
    if status not in {"available", "sold_out"} or not isinstance(sections, list) or len(sections) != 1:
        return None
    section = sections[0]
    if not isinstance(section, dict) or section.get("sectionID") != 51668:
        return None
    name = section.get("name")
    if not isinstance(name, str) or name.strip().casefold() != "dancefloor":
        return None
    if type(section.get("isSoldOut")) is not bool or section["isSoldOut"] != (status == "sold_out"):
        return None
    return status


def advance_state(report, previous):
    state = dict(previous or {
        "schema_version": 1, "event_id": 8542, "last_known_status": None,
        "last_processed_change_at": None, "episode_id": None, "sent_recipients": [],
    })
    if state.get("schema_version") != 1 or state.get("event_id") != 8542 or not isinstance(state.get("sent_recipients"), list):
        raise ValueError("Invalid email checkpoint")
    if report.get("event_id") != 8542 or report.get("target_section") != "DANCEFLOOR":
        raise ValueError("Unexpected event or section")
    changes = report.get("changes", [])
    if not isinstance(changes, list):
        raise ValueError("Invalid transition history")
    records = sorted(changes + [report], key=lambda record: timestamp(record["checked_at"]))
    for record in records:
        checked_at = record["checked_at"]
        if state["last_processed_change_at"] and timestamp(checked_at) <= timestamp(state["last_processed_change_at"]):
            continue
        known = explicit_status(record)
        if known == "available" and state["last_known_status"] != "available":
            state["episode_id"] = checked_at
            state["sent_recipients"] = []
        if known:
            state["last_known_status"] = known
        # Unknown observations advance the cursor but preserve the availability episode.
        state["last_processed_change_at"] = checked_at
    return state


def configuration(environ):
    password = environ.get("GMAIL_APP_PASSWORD", "").strip().replace(" ", "")
    sender = environ.get("SMTP_USERNAME", "").strip()
    recipients = list(dict.fromkeys(part.strip() for part in environ.get("ALERT_RECIPIENTS", "").split(",") if part.strip()))
    if not password:
        return sender, recipients, None
    if not sender or not recipients or any("\n" in value or "\r" in value or "@" not in value for value in [sender] + recipients):
        raise ValueError("Email sender or recipients are not configured")
    return sender, recipients, password


def message(sender, recipient, report, episode, now, test=False):
    observed = timestamp(report["checked_at"]).astimezone(timezone(timedelta(hours=-6)))
    email = EmailMessage()
    email["From"] = sender
    email["To"] = recipient
    email["Subject"] = ("[TEST] " if test else "") + "Dancefloor available — Martin Garrix Guatemala"
    email["Date"] = format_datetime(now)
    key = hashlib.sha256((("test:" if test else "") + "8542:" + episode + ":" + recipient).encode()).hexdigest()
    email["Message-ID"] = "<" + key + "@dancefloor-monitor.invalid>"
    email.set_content(
        ("TEST EMAIL — no actual availability change is being reported.\n\nSample of the real alert:\n\n" if test else "")
        +
        "Dancefloor is showing as available for Martin Garrix in Guatemala.\n\n"
        "Observed: " + observed.strftime("%Y-%m-%d %H:%M:%S") + " Guatemala time (UTC-6).\n"
        "Tickets: " + EVENT_URL + "\n\n"
        "The ticket site's section API explicitly reports Dancefloor as not sold out. "
        "Availability may change; checkout has not been verified and no tickets were reserved.\n"
    )
    return email


def send_alerts(report, state_path, environ=None, now=None):
    environ = os.environ if environ is None else environ
    now = now or datetime.now(timezone.utc)
    state_path = Path(state_path)
    previous = json.loads(state_path.read_text()) if state_path.exists() else None
    state = advance_state(report, previous)
    write_state(state_path, state)
    sender, recipients, password = configuration(environ)
    if password is None:
        return {"status": "pending_configuration", "reason": "GMAIL_APP_PASSWORD is not configured."}, 0
    age = now - timestamp(report["checked_at"])
    if now >= EVENT_START or explicit_status(report) != "available" or not -timedelta(seconds=60) <= age <= timedelta(minutes=20):
        return {"status": "idle", "reason": "No fresh, explicit Dancefloor availability."}, 0
    if not state["episode_id"]:
        raise ValueError("Availability episode is missing")
    pending = [recipient for recipient in recipients if recipient not in state["sent_recipients"]]
    if not pending:
        return {"status": "idle", "reason": "This availability episode was already emailed."}, 0
    sent, failed = 0, 0
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=25, context=ssl.create_default_context()) as smtp:
        smtp.login(sender, password)
        for recipient in pending:
            try:
                refused = smtp.send_message(message(sender, recipient, report, state["episode_id"], now), from_addr=sender, to_addrs=[recipient])
                if refused:
                    failed += 1
                    continue
            except (smtplib.SMTPException, OSError):
                failed += 1
                continue
            state["sent_recipients"].append(recipient)
            write_state(state_path, state)
            sent += 1
    return {"status": "error" if failed else "sent", "accepted_recipients": sent, "failed_recipients": failed}, 2 if failed else 0


def send_test(environ=None, now=None):
    """Send a labeled sample without loading ticket data or delivery checkpoints."""
    environ = os.environ if environ is None else environ
    now = now or datetime.now(timezone.utc)
    sender, recipients, password = configuration(environ)
    result = {"status": "error", "test": True, "accepted_recipients": 0, "failed_recipients": len(recipients)}
    if password is None:
        result["reason"] = "GMAIL_APP_PASSWORD is not configured."
        return result, 2
    report = {"checked_at": now.isoformat()}
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=25, context=ssl.create_default_context()) as smtp:
            smtp.login(sender, password)
            for recipient in recipients:
                try:
                    refused = smtp.send_message(message(sender, recipient, report, now.isoformat(), now, test=True), from_addr=sender, to_addrs=[recipient])
                    if refused:
                        continue
                except (smtplib.SMTPException, OSError):
                    continue
                result["accepted_recipients"] += 1
                result["failed_recipients"] -= 1
    except (smtplib.SMTPException, OSError):
        result["reason"] = "Test email authentication or delivery failed; check credentials and configuration."
        return result, 2
    if result["failed_recipients"] == 0:
        result["status"] = "sent"
    return result, 2 if result["failed_recipients"] else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", type=Path)
    parser.add_argument("--state", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--verify-login", action="store_true", help="Authenticate with Gmail without sending any message.")
    modes.add_argument("--send-test", action="store_true", help="Send a labeled sample email without reading ticket data or checkpoints.")
    args = parser.parse_args(argv)
    if not (args.verify_login or args.send_test) and (args.status is None or args.state is None):
        parser.error("--status and --state are required unless --verify-login or --send-test is used")
    try:
        if args.send_test:
            result, code = send_test()
        elif args.verify_login:
            sender, _, password = configuration(os.environ)
            if password is None:
                raise ValueError("Missing Gmail app password")
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=25, context=ssl.create_default_context()) as smtp:
                smtp.login(sender, password)
            result, code = {"status": "authenticated", "email_sent": False}, 0
        else:
            result, code = send_alerts(json.loads(args.status.read_text()), args.state)
    except (smtplib.SMTPException, OSError, ValueError, KeyError, TypeError, AttributeError):
        # SMTP exceptions can include account details, credentials, or server responses.
        result, code = {"status": "error", "reason": "Email configuration, delivery, or checkpoint persistence failed; check credentials and configuration."}, 2
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
