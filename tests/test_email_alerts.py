import contextlib
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import smtplib
import tempfile
import unittest
from unittest.mock import patch

from scripts import email_alerts


NOW = datetime(2026, 11, 8, 7, 0, tzinfo=timezone.utc)
ENV = {"SMTP_USERNAME": "sender@example.com", "ALERT_RECIPIENTS": "one@example.com,two@example.com", "GMAIL_APP_PASSWORD": "secret-password"}


def observation(status, when=NOW):
    result = {
        "event_id": 8542, "target_section": "DANCEFLOOR", "status": status,
        "checked_at": when.isoformat().replace("+00:00", "Z"),
        "sections": [{"sectionID": 51668, "name": "DANCEFLOOR", "isSoldOut": status == "sold_out"}],
    }
    if status == "unknown":
        result["sections"] = []
    return result


class EmailAlertsTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.state = Path(self.directory.name) / "email-state.json"
        self.smtp_patch = patch("scripts.email_alerts.smtplib.SMTP_SSL")
        self.smtp = self.smtp_patch.start()
        self.addCleanup(self.smtp_patch.stop)
        self.connection = self.smtp.return_value.__enter__.return_value
        self.connection.send_message.return_value = {}

    def test_sends_once_to_each_recipient_and_preserves_episode_through_unknown(self):
        self.assertEqual(email_alerts.send_alerts(observation("available"), self.state, ENV, NOW)[1], 0)
        self.assertEqual(self.connection.send_message.call_count, 2)
        email_alerts.send_alerts(observation("available", NOW + timedelta(minutes=5)), self.state, ENV, NOW + timedelta(minutes=5))
        email_alerts.send_alerts(observation("unknown", NOW + timedelta(minutes=10)), self.state, ENV, NOW + timedelta(minutes=10))
        email_alerts.send_alerts(observation("available", NOW + timedelta(minutes=15)), self.state, ENV, NOW + timedelta(minutes=15))
        self.assertEqual(self.connection.send_message.call_count, 2)
        self.assertEqual(json.loads(self.state.read_text())["episode_id"], observation("available")["checked_at"])

    def test_new_sold_out_then_available_episode_sends_again(self):
        email_alerts.send_alerts(observation("available"), self.state, ENV, NOW)
        report = observation("available", NOW + timedelta(minutes=10))
        report["changes"] = [observation("sold_out", NOW + timedelta(minutes=5)), dict(report)]
        email_alerts.send_alerts(report, self.state, ENV, NOW + timedelta(minutes=10))
        self.assertEqual(self.connection.send_message.call_count, 4)
        ids = [call.args[0]["Message-ID"] for call in self.connection.send_message.call_args_list]
        self.assertNotEqual(ids[0], ids[2])

    def test_partial_delivery_retries_only_failed_recipient(self):
        self.connection.send_message.side_effect = [{}, smtplib.SMTPRecipientsRefused({"two@example.com": "private diagnostics"})]
        result, code = email_alerts.send_alerts(observation("available"), self.state, ENV, NOW)
        self.assertEqual(code, 2)
        self.assertEqual(result["accepted_recipients"], 1)
        self.assertEqual(json.loads(self.state.read_text())["sent_recipients"], ["one@example.com"])
        self.connection.send_message.side_effect = None
        email_alerts.send_alerts(observation("available", NOW + timedelta(minutes=5)), self.state, ENV, NOW + timedelta(minutes=5))
        self.assertEqual(self.connection.send_message.call_count, 3)
        self.assertEqual(self.connection.send_message.call_args.kwargs["to_addrs"], ["two@example.com"])

    def test_unknown_sold_out_stale_and_after_event_never_send(self):
        for status, now in (("unknown", NOW), ("sold_out", NOW), ("available", NOW + timedelta(minutes=21)), ("available", email_alerts.EVENT_START)):
            with self.subTest(status=status, now=now):
                email_alerts.send_alerts(observation(status), self.state, ENV, now)
        self.smtp.assert_not_called()

    def test_requires_explicit_matching_boolean(self):
        report = observation("available")
        for key, value in (("isSoldOut", "false"), ("sectionID", 1), ("name", "VIP")):
            report["sections"] = observation("available")["sections"]
            report["sections"][0][key] = value
            email_alerts.send_alerts(report, self.state, ENV, NOW)
        self.smtp.assert_not_called()

    def test_cosmetic_name_changes_match_checker_behavior(self):
        report = observation("available")
        report["sections"][0]["name"] = " Dancefloor "
        result, code = email_alerts.send_alerts(report, self.state, ENV, NOW)
        self.assertEqual((result["status"], code), ("sent", 0))
        self.assertEqual(self.connection.send_message.call_count, 2)

    def test_missing_password_fails_without_marking_recipients_sent(self):
        result, code = email_alerts.send_alerts(observation("available"), self.state, {}, NOW)
        self.assertEqual((result["status"], code), ("error", 2))
        self.assertEqual(json.loads(self.state.read_text())["sent_recipients"], [])
        self.smtp.assert_not_called()
        # Restoring configuration must still deliver the current availability episode.
        later = NOW + timedelta(minutes=5)
        result, code = email_alerts.send_alerts(observation("available", later), self.state, ENV, later)
        self.assertEqual((result["status"], code), ("sent", 0))
        self.assertEqual(self.connection.send_message.call_count, 2)

    def test_smtp_failures_are_redacted(self):
        self.connection.login.side_effect = smtplib.SMTPAuthenticationError(535, b"secret-password private diagnostics")
        status = Path(self.directory.name) / "status.json"
        status.write_text(json.dumps(observation("available")))
        with patch.dict("os.environ", ENV, clear=True), contextlib.redirect_stdout(io.StringIO()) as output:
            code = email_alerts.main(["--verify-login"])
        self.assertEqual(code, 2)
        self.assertNotIn("secret-password", output.getvalue())
        self.assertNotIn("private diagnostics", output.getvalue())

    def test_verify_login_does_not_send_email_or_change_checkpoint(self):
        with patch.dict("os.environ", ENV, clear=True), contextlib.redirect_stdout(io.StringIO()) as output:
            code = email_alerts.main(["--verify-login"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue()), {"status": "authenticated", "email_sent": False})
        self.connection.send_message.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_verify_login_missing_secret_fails(self):
        with patch.dict("os.environ", {}, clear=True), contextlib.redirect_stdout(io.StringIO()) as output:
            code = email_alerts.main(["--verify-login"])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(output.getvalue())["status"], "error")
        self.smtp.assert_not_called()

    def test_send_test_labels_both_emails_and_never_reads_or_writes_state(self):
        self.state.write_text("unchanged checkpoint")
        with patch.dict("os.environ", ENV, clear=True), contextlib.redirect_stdout(io.StringIO()) as output:
            with patch("scripts.email_alerts.Path.read_text", side_effect=AssertionError("Must not read files")):
                with patch("scripts.email_alerts.write_state", side_effect=AssertionError("Must not write checkpoint")):
                    code = email_alerts.main(["--send-test", "--state", str(self.state), "--status", "nonexistent.json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue()), {"status": "sent", "test": True, "accepted_recipients": 2, "failed_recipients": 0})
        self.assertEqual(self.state.read_text(), "unchanged checkpoint")
        self.assertEqual(self.connection.send_message.call_count, 2)
        for call, recipient in zip(self.connection.send_message.call_args_list, ("one@example.com", "two@example.com")):
            email = call.args[0]
            self.assertEqual(email["Subject"], "[TEST] Dancefloor available — Martin Garrix Guatemala")
            self.assertEqual(email["To"], recipient)
            self.assertTrue(email.get_content().startswith("TEST EMAIL — no actual availability change is being reported."))
            self.assertIn("Sample of the real alert:", email.get_content())
            self.assertIn(email_alerts.EVENT_URL, email.get_content())

    def test_send_test_requires_password(self):
        environment = {key: value for key, value in ENV.items() if key != "GMAIL_APP_PASSWORD"}
        result, code = email_alerts.send_test(environment, NOW)
        self.assertEqual((result["status"], result["accepted_recipients"], result["failed_recipients"], code), ("error", 0, 2, 2))
        self.smtp.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_send_test_partial_failure_reports_counts_without_checkpoint(self):
        self.connection.send_message.side_effect = [{}, smtplib.SMTPRecipientsRefused({"two@example.com": "private diagnostics"})]
        result, code = email_alerts.send_test(ENV, NOW)
        self.assertEqual((result["status"], result["accepted_recipients"], result["failed_recipients"], code), ("error", 1, 1, 2))
        self.assertNotIn("private diagnostics", json.dumps(result))
        self.assertFalse(self.state.exists())

    def test_send_test_and_verify_login_are_mutually_exclusive(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            email_alerts.main(["--verify-login", "--send-test"])
        self.assertEqual(raised.exception.code, 2)
        self.smtp.assert_not_called()


if __name__ == "__main__":
    unittest.main()
