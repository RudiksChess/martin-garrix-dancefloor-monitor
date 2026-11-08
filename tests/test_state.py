import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.monitor_state import EVENT_START, merge_state, run_check, snapshot


class StateTests(unittest.TestCase):
    def observation(self, status):
        return snapshot(status, "test evidence", EVENT_START)

    def test_unknown_preserves_last_known_and_availability(self):
        available = self.observation("available")
        first = merge_state(available)
        lost = merge_state(self.observation("unknown"), first)
        self.assertEqual(lost["status"], "unknown")
        self.assertEqual(lost["last_known"], available)
        self.assertEqual(lost["last_available"], available)
        self.assertEqual([entry["status"] for entry in lost["changes"]], ["available", "unknown"])

    def test_sold_out_preserves_an_intervening_available_observation(self):
        available = self.observation("available")
        state = merge_state(available)
        state = merge_state(self.observation("sold_out"), state)
        self.assertEqual(state["last_available"], available)
        self.assertEqual(state["last_known"]["status"], "sold_out")

    def test_unchanged_status_does_not_fill_history(self):
        state = merge_state(self.observation("sold_out"))
        state = merge_state(self.observation("sold_out"), state)
        self.assertEqual(len(state["changes"]), 1)
        for index in range(60):
            state = merge_state(self.observation("available" if index % 2 else "sold_out"), state)
        self.assertEqual(len(state["changes"]), 50)

    def test_rejects_other_event_and_invalid_status(self):
        wrong = self.observation("available")
        wrong["event_id"] = 1
        with self.assertRaises(ValueError):
            merge_state(wrong)
        with self.assertRaises(ValueError):
            merge_state(self.observation("probably_available"))

    @patch("scripts.monitor_state.subprocess.run")
    def test_expired_event_does_not_request_tickets(self, run):
        with tempfile.TemporaryDirectory() as directory:
            result = run_check(Path(directory) / "status.json", now=EVENT_START)
        self.assertEqual(result["status"], "ended")
        run.assert_not_called()

    @patch("scripts.monitor_state.subprocess.run")
    def test_crashed_checker_cannot_reuse_stale_availability(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, stdout="", stderr="private diagnostics")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "status.json"
            path.write_text(json.dumps(self.observation("available")))
            result = run_check(path, now=EVENT_START.replace(day=13))
            self.assertEqual(json.loads(path.read_text())["status"], "unknown")
        self.assertEqual(result["status"], "unknown")
        self.assertNotIn("private diagnostics", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
