"""
What went wrong in the bedroom on 2026-11-25 with the PC off, put right without Home Assistant or Claude:
"TV bedroom on" with the bedroom plug offline switched on the living-room TV, and
"Start the good night routine" was no routine for Jarvis, so Claude rebuilt it and switched other things.

    .venv\\Scripts\\python.exe -m unittest discover -s tests -p test_night_2511.py
"""
import os
import sys
import json
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_room_scope import Base, CALLS, DEVICES  # noqa: E402  (isolate comes first there)

import briefing       # noqa: E402
import router         # noqa: E402
import routines       # noqa: E402


class BedroomPlugOffline(Base):
    room, busy = "Bedroom", {"Bedroom"}

    def setUp(self):
        super().setUp()
        states = [{"entity_id": e, "state": "unavailable" if e == "switch.tv_bedroom" else "off",
                   "attributes": {"friendly_name": n}} for e, n in DEVICES]
        p = mock.patch.object(briefing, "_ha_states", return_value=states)
        p.start()
        self.patches.insert(0, p)        # Base stops its patches in order: this one must go first
        router._DEV["at"] = 0

    def test_named_dead_tv_is_not_the_living_room_tv(self):
        reply = self.say("TV bedroom on")
        self.assertEqual(CALLS, [])
        self.assertIn("TV Bedroom is not reachable right now", reply)

    def test_tv_here_is_dead_says_so(self):
        reply = self.say("TV on")
        self.assertEqual(CALLS, [])
        self.assertIn("not reachable", reply)

    def test_other_room_still_works(self):
        self.say("TV in the living room on")
        self.assertEqual(CALLS, [("switch.tv", "turn_on", {})])


class LivingRoomPlugOffline(Base):
    """The dead bedroom plug changes nothing in the living room."""

    def setUp(self):
        super().setUp()
        states = [{"entity_id": e, "state": "unavailable" if e == "switch.tv_bedroom" else "off",
                   "attributes": {"friendly_name": n}} for e, n in DEVICES]
        p = mock.patch.object(briefing, "_ha_states", return_value=states)
        p.start()
        self.patches.insert(0, p)        # Base stops its patches in order: this one must go first
        router._DEV["at"] = 0

    def test_tv_on_is_the_living_room_tv(self):
        self.say("TV on")
        self.assertEqual(CALLS, [("switch.tv", "turn_on", {})])


class RoutineByName(unittest.TestCase):
    def setUp(self):
        routines.PATH.write_text(json.dumps([{"name": "Good night", "triggers": ["good night"],
                                              "steps": [{"say": "Sleep well, Sir."}]}]), encoding="utf-8")
        routines._CACHE["mtime"] = None
        self.addCleanup(lambda: routines.PATH.unlink(missing_ok=True))

    def test_name_before_the_word(self):
        for text in ("Start the good night routine.", "Good night routine start", "Good night routine",
                     "Jarvis, please start the good night routine", "Star the good night routine."):
            self.assertEqual((routines.find(text) or {}).get("name"), "Good night", text)

    def test_questions_and_edits_run_nothing(self):
        for text in ("What does the good night routine do?", "Delete the good night routine",
                     "Change the good night routine", "Create a new good night routine"):
            self.assertIsNone(routines.find(text), text)


if __name__ == "__main__":
    unittest.main()
