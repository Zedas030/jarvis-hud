"""Commands Whisper mishears or the router missed (2026-11-12 to 22) now run locally, without Claude."""
import json
import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from isolate import TMP  # noqa: E402,F401  (must come before any Jarvis module)

import heard_fix  # noqa: E402
import jarvis_mcp  # noqa: E402
import router  # noqa: E402


def dev(eid, name, alias=()):
    base = set(router._norm(name).split())
    al = set(router._norm(" ".join(alias)).split())
    return {"eid": eid, "dom": eid.split(".")[0], "name": name, "base": base, "words": base | al, "alias": al}


HUE = dev("light.bedroom_hue", "Hue Bedroom")
LED = dev("light.light", "LED", ["Living room", "Light"])
PRINTER = dev("switch.printer_3d", "3DPrinter", ["3D-Printer", "3D Printer", "Printer"])
DEVICES = [HUE, LED, PRINTER]
ROOMS = {"Bedroom": {"light.bedroom_hue"}, "Living room": {"light.light", "switch.printer_3d"}}


class Table(unittest.TestCase):
    """Entries a user would put into config/heard.json (the file itself is not in git) put these right."""
    FIXES = {"males": "mails", "mark as red": "mark as read", "like songs": "liked songs", "tiger": "timer",
             "air fryer fire": "air purifier"}

    def setUp(self):
        heard_fix.PATH.write_text(json.dumps({"fixes": self.FIXES}), encoding="utf-8")
        heard_fix._TABLE.update(mtime=None, rules=[])

    def tearDown(self):
        heard_fix.PATH.unlink(missing_ok=True)

    def test_what_was_said(self):
        for heard, meant in (("Read my males.", "Read my mails."),
                             ("Mark as red.", "mark as read."),
                             ("Play my like songs in the living room.", "Play my liked songs in the living room."),
                             ("Cancel the tiger.", "Cancel the timer."),
                             ("Air fryer fire on.", "air purifier on.")):
            self.assertEqual(heard_fix.fix(heard), meant)

    def test_real_words_stay(self):
        for text in ("Is the air fryer done?", "How humid is it?", "Timer for 5 minutes"):
            self.assertEqual(heard_fix.fix(text), text)


class Rules(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def home(name, args):
            self.calls.append((args["entity_id"], args["service"], args.get("data") or {}))
            return f"Done: {args['entity_id']}."
        self.room = "Bedroom"
        for target, name, value in (
                (router, "_devices", lambda: DEVICES),
                (router, "_scope", lambda n, room=None: {"room": self.room, "sure": True, "candidates": [self.room],
                                                         "status": "ok"}),
                (jarvis_mcp, "_home", home)):
            p = unittest.mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = unittest.mock.patch("room_scope.eids", lambda r: ROOMS.get(r, set()))
        p.start()
        self.addCleanup(p.stop)

    def test_brighter_without_a_lamp_switched_before(self):
        self.assertTrue(router._brightness(router._norm("Light brighter.")))
        self.assertTrue(router._brightness(router._norm("Make the light a bit dimmer, please.")))
        self.assertEqual(self.calls, [("light.bedroom_hue", "turn_on", {"brightness_step_pct": 25}),
                                      ("light.bedroom_hue", "turn_on", {"brightness_step_pct": -25})])
        self.assertEqual(router._SWITCHED["devs"], [HUE])          # "even brighter" follows up locally

    def test_brightness_needs_a_lamp_and_no_question(self):
        self.room = "Kitchen"
        self.assertIsNone(router._brightness(router._norm("Light brighter.")))   # no lamp there: Claude asks
        self.assertIsNone(router._brightness(router._norm("Why is the light brighter?")))
        self.assertIsNone(router._brightness(router._norm("Is it brighter outside?")))
        self.assertEqual(self.calls, [])

    def test_printer_socket_not_cut_while_printing(self):
        with unittest.mock.patch.object(router, "_printing", return_value=True):
            self.assertIsNone(router._home(router._norm("3D printer off.")))
        self.assertEqual(self.calls, [])
        with unittest.mock.patch.object(router, "_printing", return_value=False):
            self.assertTrue(router._home(router._norm("3D printer off.")))
        self.assertTrue(router._home(router._norm("3D printer on.")))
        self.assertEqual([c[:2] for c in self.calls], [("switch.printer_3d", "turn_off"), ("switch.printer_3d", "turn_on")])

    def test_unknown_printer_state_counts_as_busy(self):
        with unittest.mock.patch("briefing._ha_states", side_effect=OSError("HA gone")):
            self.assertTrue(router._printing())

    def test_room_and_list_without_a_verb(self):
        with unittest.mock.patch.object(jarvis_mcp, "_music", return_value="Done, the music is playing.") as music, \
                unittest.mock.patch.object(router, "_music_target", return_value="Living room"):
            self.assertTrue(router._liked(router._norm("Living room, liked songs.")))
            self.assertIsNone(router._liked(router._norm("Which liked songs did I hear in the living room?")))
        music.assert_called_once_with({"action": "liked", "room": "Living room"})


class Devices(unittest.TestCase):
    def test_satellite_lights_are_no_room_lights(self):
        states = [{"entity_id": "light.home_assistant_voice_a1b2c3_led_ring", "state": "off",
                   "attributes": {"friendly_name": "Home Assistant Voice LED Ring"}},
                  {"entity_id": "light.esp32_s3_box_3_b2c3d4_screen", "state": "on", "attributes": {"friendly_name": "Screen"}},
                  {"entity_id": "light.bedroom_hue", "state": "off", "attributes": {"friendly_name": "Hue Bedroom"}}]
        self.addCleanup(router._DEV.update, dict(router._DEV))
        with unittest.mock.patch("briefing._ha_states", return_value=states), \
                unittest.mock.patch.object(router, "_aliases", return_value={}), \
                unittest.mock.patch("jarvis_mcp.metering_only", return_value={}):
            router._DEV["at"] = 0
            self.assertEqual([d["eid"] for d in router._devices()], ["light.bedroom_hue"])


if __name__ == "__main__":
    unittest.main()
