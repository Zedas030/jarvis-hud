"""house_now: the devices' states go into the context, so a house question needs no home_states round trip."""
import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from isolate import TMP  # noqa: E402,F401  (must come before any Jarvis module)

import commands  # noqa: E402
import ha_events  # noqa: E402
import house_now  # noqa: E402


def st(eid, state, **attrs):
    return {"entity_id": eid, "state": state, "attributes": attrs}


STATES = [
    st("fan.core_300s_series", "on", friendly_name="Core 300S Series", preset_mode="sleep"),
    st("switch.air_purifier", "on", friendly_name="Air purifier"),
    st("light.bedroom_hue", "on", friendly_name="Hue Bedroom", brightness=128),
    st("climate.bedroom_left", "heat", friendly_name="Bedroom left", current_temperature=17.3, temperature=20),
    st("climate.living_room_right", "off", friendly_name="Living Room Right", current_temperature=19.1, temperature=20),
    st("sensor.temperature_humidity_sensor_temperature_2", "18.5", friendly_name="Bedroom temperature",
       device_class="temperature", unit_of_measurement="°C"),
    st("sensor.x1c_print_bed_temperature", "60", friendly_name="Print bed", device_class="temperature"),
    st("media_player.bedroom", "playing", friendly_name="Sonos", media_artist="Daft Punk", media_title="Veridis Quo"),
    st("media_player.echo", "idle", friendly_name="Echo"),
    st("switch.fridge", "on", friendly_name="Fridge"),
    st("switch.p110_internet_access", "on", friendly_name="P110 Internet access"),
    st("switch.respeaker_bedroom_mic_mute", "off", friendly_name="ReSpeaker Mic mute"),
    st("light.broken", "unavailable", friendly_name="Broken"),
    st("switch.kitchen_boiler", "off", friendly_name="Kitchen Boiler"),
]
ROOMS = {"fan.core_300s_series": "Bedroom", "switch.air_purifier": "Bedroom", "light.bedroom_hue": "Bedroom",
         "climate.bedroom_left": "Bedroom", "climate.living_room_right": "Living room",
         "media_player.bedroom": "Bedroom", "switch.fridge": "Kitchen"}
METERS = {"switch.air_purifier": "fan.core_300s_series"}


class Lines(unittest.TestCase):
    def setUp(self):
        self.text = "\n".join(house_now.lines(STATES, lambda e: ROOMS.get(e, ""), METERS))

    def test_what_a_question_needs(self):
        t = self.text
        self.assertIn("Core 300S Series = Air purifier (fan.core_300s_series): on, mode sleep", t)
        self.assertIn("Air purifier (switch.air_purifier): on, metering socket only, never switch, device: fan.core_300s_series", t)
        self.assertIn("Hue Bedroom (light.bedroom_hue): on, 50 %", t)
        self.assertIn("Bedroom left (climate.bedroom_left): heating, at the radiator 17.3 °C, target 20 °C", t)
        self.assertIn("Living Room Right (climate.living_room_right): off, at the radiator 19.1 °C\n", t + "\n")
        self.assertIn("Bedroom (sensors: Bedroom temperature 18.5 °C)", t)   # room from the sensor's name
        self.assertIn("playing, Daft Punk – Veridis Quo", t)

    def test_noise_left_out(self):
        for gone in ("Print bed", "Echo", "Fridge", "P110", "Mic mute", "Broken"):
            self.assertNotIn(gone, self.text)
        self.assertTrue(self.text.endswith("no room: Kitchen Boiler (switch.kitchen_boiler): off"))


class Block(unittest.TestCase):
    def test_only_with_the_live_copy_and_capped(self):
        with unittest.mock.patch.object(ha_events, "states", return_value=None):
            self.assertEqual(house_now.block(), "")
        with unittest.mock.patch.object(ha_events, "states", return_value=STATES * 40), \
                unittest.mock.patch("room_scope.room_of", lambda e: ROOMS.get(e, "")), \
                unittest.mock.patch("jarvis_mcp.metering_only", return_value=METERS), \
                unittest.mock.patch.object(house_now, "MAX_CHARS", 300):
            b = house_now.block()
        self.assertTrue(b.startswith("House now (live from Home Assistant):"))
        self.assertLessEqual(len(b), 302)

    def test_switched_off(self):
        with unittest.mock.patch.object(house_now, "ENABLED", False):
            self.assertEqual(house_now.block(), "")

    def test_only_house_questions_carry_it(self):
        with unittest.mock.patch.object(house_now, "block", return_value="House now (live from Home Assistant):\nX"):
            self.assertIn("House now", commands.lean_prefix("Is the light on?", ["memory", "home", "web"]))
            self.assertNotIn("House now", commands.lean_prefix("Who was Goethe?", ["memory", "web"]))


if __name__ == "__main__":
    unittest.main()
