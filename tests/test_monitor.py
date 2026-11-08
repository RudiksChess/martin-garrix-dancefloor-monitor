import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

import monitor


FIXTURE = Path(__file__).parent / "fixtures" / "sections-sold-out.json"


class ClassificationTests(unittest.TestCase):
    def setUp(self):
        self.sections = json.loads(FIXTURE.read_text())

    def test_sold_out_despite_positive_price_and_price_count(self):
        status, evidence, _ = monitor.classify_sections(self.sections)
        self.assertEqual(status, "sold_out")
        self.assertEqual(evidence[0]["lowestPriceAvailable"], 790.0)
        self.assertEqual(evidence[0]["availablePricesQuantity"], 1)
        self.assertEqual(len(evidence), 1)

    def test_available_is_explicit_false_boolean(self):
        self.sections[-1]["isSoldOut"] = False
        self.assertEqual(monitor.classify_sections(self.sections)[0], "available")

    def test_missing_target_is_unknown(self):
        self.assertEqual(monitor.classify_sections(self.sections[:-1])[0], "unknown")

    def test_missing_or_non_boolean_sold_out_is_unknown(self):
        for bad_value in (None, "false", "true", 0, 1, [], {}):
            with self.subTest(bad_value=bad_value):
                self.sections[-1]["isSoldOut"] = bad_value
                self.assertEqual(monitor.classify_sections(self.sections)[0], "unknown")
        del self.sections[-1]["isSoldOut"]
        self.assertEqual(monitor.classify_sections(self.sections)[0], "unknown")

    def test_duplicate_target_is_unknown(self):
        self.sections.append(copy.deepcopy(self.sections[-1]))
        self.assertEqual(monitor.classify_sections(self.sections)[0], "unknown")

    def test_id_or_name_drift_requires_review(self):
        self.sections[-1]["sectionID"] = 999
        self.assertEqual(monitor.classify_sections(self.sections)[0], "unknown")
        self.sections[-1]["sectionID"] = monitor.TARGET_SECTION_ID
        self.sections[-1]["name"] = "VIP DANCEFLOOR"
        self.assertEqual(monitor.classify_sections(self.sections)[0], "unknown")

    def test_malformed_payload_is_unknown(self):
        for payload in ({"error": "blocked"}, None, [], [None], ["DANCEFLOOR"], [{"name": "DANCEFLOOR"}]):
            with self.subTest(payload=payload):
                self.assertEqual(monitor.classify_sections(payload)[0], "unknown")

    def test_evidence_does_not_copy_unexpected_fields(self):
        self.sections[-1]["access_token"] = "secret-value"
        self.assertNotIn("secret-value", json.dumps(monitor.classify_sections(self.sections)))


class FetchAndOutputTests(unittest.TestCase):
    def test_guest_flow_only_authenticates_anonymous_session_and_reads_sections(self):
        with patch("monitor.read_response", side_effect=['{"access_token":"guest-test"}', FIXTURE.read_text()]) as read:
            sections = monitor.fetch_sections()
        self.assertEqual(len(sections), 3)
        self.assertEqual(read.call_count, 2)
        auth_request = read.call_args_list[0].args[1]
        section_request = read.call_args_list[1].args[1]
        self.assertEqual(auth_request.full_url, monitor.AUTH_URL)
        self.assertEqual(auth_request.get_method(), "POST")
        self.assertEqual(auth_request.data, b"")
        self.assertEqual(section_request.full_url, monitor.SECTIONS_URL)
        self.assertEqual(section_request.get_method(), "GET")
        self.assertEqual(section_request.get_header("Authorization"), "Bearer guest-test")

    def test_missing_guest_token_is_unknown(self):
        with patch("monitor.read_response", return_value='{"message":"queue"}'):
            self.assertEqual(monitor.check()["status"], "unknown")

    def test_unexpected_redirect_is_rejected(self):
        request = monitor.urllib.request.Request(monitor.SECTIONS_URL)
        for url in ("http://api.eticket.com.gt/status", "https://untrusted.example/", "https://user:secret@api.eticket.com.gt/"):
            with self.subTest(url=url), self.assertRaises(monitor.CheckError):
                monitor.SafeRedirectHandler().redirect_request(request, None, 302, "redirect", {}, url)

    def test_http_and_network_errors_are_unknown_and_redacted(self):
        errors = [
            urllib.error.HTTPError("https://example.com/?token=secret", 429, "secret", {}, None),
            urllib.error.URLError("secret"),
            TimeoutError("secret"),
            json.JSONDecodeError("secret", "secret", 0),
        ]
        for error in errors:
            with self.subTest(error=type(error)), patch("monitor.fetch_sections", side_effect=error):
                result = monitor.check()
                self.assertEqual(result["status"], "unknown")
                self.assertNotIn("secret", json.dumps(result))

    def test_output_fixture_mode_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "nested" / "latest.json"
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                code = monitor.main(["--input-json", str(FIXTURE), "--output", str(output)])
            self.assertEqual(code, 0)
            result = json.loads(stdout.getvalue())
            self.assertEqual(result, json.loads(output.read_text()))
            self.assertEqual(result["status"], "sold_out")
            self.assertTrue(result["checked_at"].endswith("Z"))
            self.assertEqual(list(output.parent.iterdir()), [output])

            broken = Path(directory) / "bad.json"
            broken.write_text("invalid json")
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                code = monitor.main(["--input-json", str(broken)])
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(stdout.getvalue())["status"], "unknown")

    def test_output_failure_is_reported(self):
        with patch("monitor.atomic_write", side_effect=PermissionError("secret")):
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                code = monitor.main(["--input-json", str(FIXTURE), "--output", "denied.json"])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(stdout.getvalue())["status"], "unknown")
        self.assertNotIn("secret", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
