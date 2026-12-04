import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import main
from scripts import restart_when_idle


class RestartScheduleSafetyTests(unittest.TestCase):
    def test_restart_waits_for_overdue_and_near_schedules(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(main, "SCHEDULE_DIR", Path(tmp)):
            path = Path(tmp) / "schedule.json"
            for delay in (-5, 10):
                with self.subTest(minutes=delay):
                    target = dt.datetime.now() + dt.timedelta(minutes=delay)
                    path.write_text(json.dumps({"status": "waiting_execute", "run_at": target.isoformat()}), encoding="utf-8")
                    self.assertTrue(restart_when_idle.pending_schedule_near_now())
            target = dt.datetime.now() + dt.timedelta(minutes=30)
            path.write_text(json.dumps({"status": "waiting_execute", "run_at": target.isoformat()}), encoding="utf-8")
            self.assertFalse(restart_when_idle.pending_schedule_near_now())


if __name__ == "__main__":
    unittest.main()
