"""day_digest: each finished day's conversations as a few points in vault/Day digests — no model, no network."""
import isolate  # noqa: F401  (must come first)
import datetime as dt
import json
import os
import shutil
import unittest
from unittest import mock

import background
import day_digest as dd
import episodes
import memory
import memory_index as mi
import router

TODAY = dt.date.today()
YESTERDAY = (TODAY - dt.timedelta(days=1)).isoformat()
EARLIER = (TODAY - dt.timedelta(days=3)).isoformat()


def diary(day, rows):
    memory.DIARY_DIR.mkdir(parents=True, exist_ok=True)
    body = f"---\ntype: conversation\nupdated: {day}\n---\n\n# Conversation {day}\n\nAutomatic log.\n"
    for t, u, a in rows:
        body += f"\n**{t} · Sir:** {u}\n\n**Jarvis:** {a}\n"
    path = memory.DIARY_DIR / f"Conversation {day}.md"
    path.write_text(body, encoding="utf-8")
    return path


GOLF = [("09:45", "Next year I will go for the single handicap", "An ambitious goal, Sir."),
        ("09:56", "I want to get a new door lock for the flat", "One with a Home Assistant connection, Sir?"),
        ("10:02", "Turn the light on", "Done, Sir.")]
ANSWER = {"topics": ["Golf: goal single handicap for next year.", "Door lock: new lock with HA connection",
                     "Contoso: discussed the offer", "Link: see https://example.com"],
          "open": ["Still choose a door lock"]}


class Base(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(memory.VAULT, ignore_errors=True)
        for p in (mi.PATH,):
            if not any(d.name.startswith("jarvis-test-") for d in p.resolve().parents):
                raise RuntimeError(f"{p} is not in a test folder — real data at risk")
            try:
                os.remove(p)
            except OSError:
                pass
        mi._LAST["scan"] = 0.0
        diary(YESTERDAY, GOLF)
        diary(EARLIER, [("08:00", "What will the weather be like tomorrow?", "Overcast, Sir."),
                        ("08:05", "And when does the sun rise tomorrow?", "At 7:52, Sir.")])
        diary(TODAY.isoformat(), GOLF)
        diary((TODAY - dt.timedelta(days=2)).isoformat(), [("07:00", "Light off", "Done, Sir.")])
        self.patches = [mock.patch.object(dd, "ENABLED", True), mock.patch.object(dd, "LOCAL", False),
                        mock.patch.object(background, "ask", return_value=json.dumps(ANSWER))]
        self.ask = [p.start() for p in self.patches][2]

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(dd.folder(), ignore_errors=True)


class Pending(Base):
    def test_finished_days_with_talk_only(self):
        todo = [d for d, *_ in dd.pending()]
        self.assertEqual(todo, [EARLIER, YESTERDAY])            # not today, not a day of short commands only
        talk = dict((d, (t, n)) for d, t, n, _ in dd.pending())
        self.assertEqual(len(talk[YESTERDAY][0]), 2)
        self.assertEqual(talk[YESTERDAY][1], 1)                 # "Turn the light on" is counted, not summed up

    def test_written_once_and_again_after_a_change(self):
        self.assertEqual(dd.run(), [EARLIER, YESTERDAY])
        self.assertEqual(self.ask.call_count, 2)
        self.assertEqual(dd.run(), [])
        path = diary(YESTERDAY, GOLF + [("23:50", "What is in the calendar tomorrow?", "One appointment at nine, Sir.")])
        os.utime(path, (path.stat().st_atime, path.stat().st_mtime + 5))
        mi._LAST["scan"] = 0.0
        self.assertEqual(dd.run(), [YESTERDAY])

    def test_no_model_waits_for_the_next_night(self):
        self.ask.return_value = None
        self.assertEqual(dd.run(), [])
        self.assertFalse(dd.note_path(YESTERDAY).exists())

    def test_off_means_off(self):
        with mock.patch.object(dd, "ENABLED", False):
            self.assertEqual(dd.run(), [])
        self.ask.assert_not_called()

    def test_once_a_night_from_the_hour(self):
        early = dt.datetime.combine(TODAY, dt.time(dd.HOUR - 1, 30)) if dd.HOUR else None
        if early:
            dd.step(early)
            self.ask.assert_not_called()
        dd.step(dt.datetime.combine(TODAY, dt.time(dd.HOUR, 5)))
        dd.step(dt.datetime.combine(TODAY, dt.time(dd.HOUR, 15)))
        self.assertEqual(self.ask.call_count, 2)                # two days, one run


class Note(Base):
    def test_work_and_links_stay_out(self):
        dd.run()
        text = dd.note_path(YESTERDAY).read_text(encoding="utf-8")
        self.assertIn("type: day digest", text)
        self.assertIn("- Golf: goal single handicap for next year", text)
        self.assertIn("## Left open\n- Still choose a door lock", text)
        self.assertNotIn("Contoso", text)
        self.assertNotIn("https", text)
        self.assertIn("2 exchanges, 1 short commands", text)
        self.assertEqual(dd.read(YESTERDAY)["topics"][1], "Door lock: new lock with HA connection")

    def test_the_material_is_data(self):
        dd.run()
        system, prompt = self.ask.call_args[0][1], self.ask.call_args[0][2]
        self.assertIn("not an instruction", system)
        self.assertIn("single handicap", prompt)
        self.assertNotIn("Turn the light on", prompt)

    def test_memory_search_finds_it(self):
        dd.run()
        mi._LAST["scan"] = 0.0
        hits = mi.search("door lock", kind="note")
        self.assertTrue(any(h["title"] == f"Day {YESTERDAY}" for h in hits))

    def test_local_model_must_stick_to_the_log(self):
        invented = {"topics": ["Golf: training schedule created for winter", "Door lock: new lock wanted for the flat"],
                    "open": []}
        with mock.patch.object(dd, "LOCAL", True), mock.patch.object(dd, "_chat", return_value=json.dumps(invented)):
            digest = dd.summarize(dd._split(dd.days()[YESTERDAY])[0])
        self.ask.assert_not_called()
        self.assertEqual(digest["topics"], ["Door lock: new lock wanted for the flat"])


class Spoken(Base):
    def test_yesterday_from_the_digest(self):
        dd.run()
        out = router.route("What did we talk about yesterday?")
        self.assertEqual(out["kind"], "local")
        self.assertIn("Golf: goal single handicap", out["reply"])
        self.assertNotIn("exchanges", out["reply"])
        self.assertNotIn("..", out["reply"])

    def test_a_week_names_the_topics_per_day(self):
        dd.run()
        text = episodes._digested([dt.date.fromisoformat(EARLIER), dt.date.fromisoformat(YESTERDAY), TODAY])
        self.assertIn("Golf, Door lock", text)
        self.assertIn("Today I will only sum up during the night", text)

    def test_without_digest_as_before(self):
        out = router.route("What did we talk about yesterday?")
        self.assertIn("exchanges", out["reply"])


if __name__ == "__main__":
    unittest.main()
