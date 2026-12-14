"""router._climate_night: "leave the heating on tonight" sets the HA flag that skips the bedroom's night switch-off."""
import isolate  # noqa: F401  (must come first)
import unittest
from unittest import mock

import router

HOME = {"climate_groups": {"Bedroom": ["climate.bedroom_left", "climate.bedroom_right"],
                           "Living room": ["climate.living_room_left"]}}


class ClimateNight(unittest.TestCase):
    def run_route(self, text, state="heat"):
        calls = []

        def ha(path, body=None):
            calls.append((path, body))
            return {"state": state} if body is None else []
        with mock.patch("jarvis_mcp._ha", side_effect=ha), \
                mock.patch("jarvis_mcp._home", return_value="Done.") as home, \
                mock.patch("jarvis_profile._load_home", return_value=HOME):
            r = router.route(text)
        return r, [c for c in calls if c[1] is not None], home

    def test_keep_on_sets_flag(self):
        for text in ("Leave the heating on tonight", "Keep the heating on all night",
                     "Don't switch the heating off tonight"):
            r, posts, home = self.run_route(text)
            self.assertEqual(r["kind"], "local", text)
            self.assertIn("stays on tonight", r["reply"])
            self.assertEqual(posts, [("/api/services/input_boolean/turn_on",
                                      {"entity_id": "input_boolean.jarvis_heating_night_on"})])
            home.assert_not_called()

    def test_keep_on_turns_off_heating_on(self):
        r, _, home = self.run_route("Leave the heating on tonight", state="off")
        self.assertIn("switched it on", r["reply"])
        self.assertEqual(home.call_count, 2)
        self.assertEqual(home.call_args.args[1]["data"], {"hvac_mode": "heat"})

    def test_back_to_normal(self):
        r, posts, _ = self.run_route("Switch the heating off tonight as usual")
        self.assertIn("normal rule", r["reply"])
        self.assertEqual(posts[0][0], "/api/services/input_boolean/turn_off")

    def test_plain_commands_untouched(self):
        self.assertIsNone(router._climate_night(router._norm("Heating on")))
        self.assertIsNone(router._climate_night(router._norm("Leave the light on tonight")))


if __name__ == "__main__":
    unittest.main()
