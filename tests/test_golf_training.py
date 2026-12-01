"""golf_training: the Trackman coach's summary from the PC, spoken locally — no PC, no network, no Claude."""
import isolate  # noqa: F401  (must come first)
import datetime as dt
import json
import os
import unittest

import golf_training as gt
import memory
import memory_index as mi
import router

TODAY = dt.date.today()
D1 = (TODAY - dt.timedelta(days=3)).isoformat()
D2 = (TODAY - dt.timedelta(days=1)).isoformat()


def target(label, value, ok, goal="at least 1"):
    return {"label": label, "area": "contact", "value": value, "goal": goal, "ok": ok}


DATA = {
    "updated": f"{D2}T21:10:00Z", "coach_date": D2,
    "verdict": "For handicap 25 you have a lot of speed. You lose shots through contact. The rest is fine tuning.",
    "work_on": ["Contact before speed: 80 percent swing", "Irons: come from the inside", "Driver: small tee"],
    "days": [
        {"day": D1, "label": "Lesson at Example Club", "shots": 21, "rounds": [], "driver_carry": None,
         "targets": [target("Irons club path Ø", "1.5°", True)]},
        {"day": D2, "label": "Simulator, 2 rounds", "shots": 161, "driver_carry": 221,
         "rounds": [{"course": "Bonnie Briar Country Club", "gross": 93, "to_par": 22}],
         "targets": [target("Driver smash Ø", "1.41", False), target("Driver launch Ø", "11.7°", True),
                     target("Driver spin Ø", "2,654 rpm", True)]},
    ],
}


class Base(unittest.TestCase):
    def setUp(self):
        if not any(d.name.startswith("jarvis-test-") for d in gt.PATH.resolve().parents):
            raise RuntimeError(f"{gt.PATH} is not in a test folder — real data at risk")
        gt.PATH.parent.mkdir(parents=True, exist_ok=True)
        gt.PATH.write_text(json.dumps(DATA), encoding="utf-8")

    def tearDown(self):
        gt.PATH.unlink(missing_ok=True)
        (memory.MEMORY_DIR / gt.NOTE).unlink(missing_ok=True)

    def say(self, text):
        out = router.route(text)
        self.assertEqual(out["kind"], "local", f"{text!r} went to the LLM")
        return out["reply"]


class Spoken(Base):
    def test_last_training(self):
        reply = self.say("How was my training?")
        self.assertIn("Simulator, 2 rounds: 161 shots", reply)
        self.assertIn("221 metres", reply)
        self.assertIn("Bonnie Briar Country Club in 93 shots", reply)
        self.assertIn("2 of 3", reply)
        self.assertIn("Driver launch and Driver spin", reply)
        self.assertIn("The coach says: “For handicap 25 you have a lot of speed.", reply)

    def test_wordings(self):
        for text in ("How did the golf training go?", "How was the last training in the simulator?",
                     "Jarvis, how did my training go?", "How was the lesson?"):
            self.assertIn("shots", self.say(text), text)

    def test_a_named_day(self):
        d = dt.date.fromisoformat(D1)
        weekday, month = gt.WEEKDAYS[d.weekday()], gt.MONTHS[d.month - 1]
        reply = self.say(f"How was my training on {weekday}?")
        self.assertIn("Lesson at Example Club: 21 shots", reply)
        self.assertNotIn("coach says", reply)                # the verdict belongs to the newest day
        self.assertIn("no Trackman training", gt.handle(router._norm("How was my training 20 days ago?")))
        self.assertIn("Lesson at Example Club", self.say(f"How was the training on {month} {d.day}?"))
        self.assertIn("Lesson at Example Club", self.say(f"How was the training on the {d.day}th of {month}?"))
        self.assertIn("Lesson at Example Club", self.say("How was the last lesson?"))

    def test_what_to_practice(self):
        reply = self.say("What should I practise next in golf?")
        self.assertIn("Contact before speed", reply)
        self.assertIn("Driver: small tee", reply)
        self.assertIn("Its verdict", reply)
        self.assertIn("Contact before speed", self.say("What does the golf coach say?"))

    def test_other_things_stay_out(self):
        for text in ("How was my strength training?", "What is the golf weather like tomorrow?",
                     "What should I cook today?", "How was the weather while running?", "How was my English lesson?",
                     "Tell me about neural network training"):
            self.assertIsNone(gt.handle(router._norm(text)), text)

    def test_no_file_yet(self):
        gt.PATH.unlink()
        self.assertIn("no data", self.say("How was my training?"))


class Note(Base):
    def test_note_for_memory_search(self):
        self.assertTrue(gt.sync_note())
        self.assertFalse(gt.sync_note())                    # unchanged file: nothing to do
        text = (memory.MEMORY_DIR / gt.NOTE).read_text(encoding="utf-8")
        self.assertIn("- reached: Driver launch Ø 11.7° (target at least 1)", text)
        self.assertIn("- Round Bonnie Briar Country Club: 93 shots (+22)", text)
        self.assertLess(text.index(D2), text.index(D1))     # newest first
        self.assertNotIn("Driver launch", memory.core_memory())   # on demand: only its name in every prompt
        mi._LAST["scan"] = 0.0
        self.assertTrue(any("Trackman" in h["title"] for h in mi.search("Driver launch")))

    def test_new_file_rewrites_the_note(self):
        gt.sync_note()
        note = memory.MEMORY_DIR / gt.NOTE
        os.utime(note, (note.stat().st_atime, note.stat().st_mtime - 60))
        self.assertTrue(gt.sync_note())


if __name__ == "__main__":
    unittest.main()
