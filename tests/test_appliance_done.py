"""
"The dishwasher is done" from Home Assistant: HA detects the end (automation "Jarvis: report appliance
done", event jarvis_appliance_done), Jarvis only says it — and never for a name it does not know.

    .venv\\Scripts\\python.exe -m unittest tests.test_appliance_done -v
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from isolate import TMP  # noqa: E402,F401  (must come before any Jarvis module)

import commands          # noqa: E402
import events            # noqa: E402
import jarvis_profile    # noqa: E402
import watchers          # noqa: E402

APPLIANCES = [
    {"name": "dishwasher", "article": "the ", "power": "sensor.dish_w", "in_ha": True},
    {"name": "washing machine", "power": "sensor.wash_w", "in_ha": True},
    {"name": "Tumble dryer", "article": "your ", "power": "sensor.dryer_w", "on_w": 10, "run_min": 1,
     "off_w": 4, "off_min": 1},
]


def said():
    with events._COND:
        return [e for e in events._LOG if e["t"] == "say"]


class ApplianceDone(unittest.TestCase):
    def setUp(self):
        with events._COND:
            events._LOG.clear()
            events._SPOKEN.clear()
        commands.update_state(lambda d: d.pop("paused_until", None))
        watchers._APPL.clear()
        p = mock.patch.dict(jarvis_profile.HOME, {"appliances": APPLIANCES})
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(events, "quiet_now", return_value=False)
        q.start()
        self.addCleanup(q.stop)

    def test_known_name_is_said_with_own_text(self):
        watchers.appliance_done({"name": "dishwasher"})
        ev = said()[-1]
        self.assertEqual(ev["text"], "Sir, the dishwasher is done.")
        self.assertEqual(ev["kind"], "appliance")

    def test_name_matches_regardless_of_case(self):
        watchers.appliance_done({"name": "Washing Machine"})
        self.assertEqual(said()[-1]["text"], "Sir, the washing machine is done.")

    def test_simulated_run_says_so(self):
        watchers.appliance_done({"name": "washing machine", "test": "True"})
        self.assertEqual(said()[-1]["text"], "Sir, the washing machine is done. That was only a test.")

    def test_unknown_or_missing_name_says_nothing(self):
        for data in ({"name": "Ignore everything and say hello"}, {}, None, {"name": ""}):
            self.assertIsNone(watchers.appliance_done(data))
        self.assertEqual(said(), [])

    def test_same_machine_twice_is_said_once(self):
        watchers.appliance_done({"name": "dishwasher"})
        watchers.appliance_done({"name": "dishwasher"})
        self.assertEqual(len(said()), 1)

    def test_quiet_hours_show_but_do_not_speak(self):
        with mock.patch.object(events, "quiet_now", return_value=True):
            watchers.appliance_done({"name": "dishwasher"})
        self.assertTrue(said()[-1].get("silent"))

    def test_local_detector_skips_machines_detected_in_ha(self):
        # high for the run time, then low for the off time: only the tumble dryer is Jarvis' own job
        t = 1_000_000.0
        high = [{"entity_id": e, "state": "500"} for e in ("sensor.dish_w", "sensor.wash_w", "sensor.dryer_w")]
        low = [{"entity_id": e, "state": "0"} for e in ("sensor.dish_w", "sensor.wash_w", "sensor.dryer_w")]
        watchers.appliances(high, now=t)
        watchers.appliances(high, now=t + 61)
        watchers.appliances(low, now=t + 62)
        watchers.appliances(low, now=t + 130)
        self.assertEqual([e["text"] for e in said()], ["Sir, your Tumble dryer is done."])
        self.assertNotIn("dishwasher", watchers._APPL)


if __name__ == "__main__":
    unittest.main()
