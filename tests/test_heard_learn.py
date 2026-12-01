"""heard_learn: short requests Claude had to answer that sound like a sentence the router knows -> a heard.json card."""
import datetime as dt
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from isolate import TMP  # noqa: E402,F401  (must come before any Jarvis module)

import heard_fix  # noqa: E402
import heard_learn  # noqa: E402
import proposals  # noqa: E402

NOW = time.mktime((2026, 11, 26, 23, 0, 0, 0, 0, -1))


def row(minutes_ago, message, route, ms=3000, seconds=0):
    at = dt.datetime.fromtimestamp(NOW - minutes_ago * 60 + seconds).strftime("%Y-%m-%d %H:%M:%S")
    return {"at": at, "route": route, "message": message, "ms": ms}


class Base(unittest.TestCase):
    def setUp(self):
        for p in (heard_learn.USAGE, heard_learn.STATE, heard_fix.PATH, proposals.PATH):
            # 2026-11-26 this file reached the server before isolate.py knew heard_learn, and setUp wiped
            # the real logs/usage.jsonl — every path is checked before anything is deleted
            # (a test folder of isolate.py, not necessarily this TMP: the full run may load isolate twice)
            if not any(d.name.startswith("jarvis-test-") for d in p.resolve().parents):
                raise RuntimeError(f"{p} is not in the test folder — real data at risk, isolate.py lacks an entry")
        for p in (heard_learn.USAGE, heard_learn.STATE, heard_fix.PATH, proposals.PATH):
            p.unlink(missing_ok=True)
        heard_fix.PATH.write_text(json.dumps({"fixes": {"males": "mails"}}), encoding="utf-8")
        self.rows = [row(300, "Music on.", "local:music"), row(200, "Music on.", "local:music"),
                     row(250, "Favourite songs on.", "local:liked"), row(150, "Favourite songs on.", "local:liked"),
                     row(100, "Lights off.", "local:home"), row(90, "Lights off.", "local:home")]

    def write(self, *extra):
        heard_learn.USAGE.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [*self.rows, *extra]),
                                     encoding="utf-8")

    def keys(self):
        return {c["key"]: c["meant"] for c in heard_learn.find(14, NOW)}


class Sound(unittest.TestCase):
    def test_sound_code(self):
        self.assertEqual(heard_learn.phonetic("Stephen"), heard_learn.phonetic("Steven"))
        self.assertEqual(heard_learn.phonetic("Music"), "684")
        self.assertEqual(heard_learn.phonetic("um"), heard_learn.phonetic("on"))

    def test_alike_scores_higher(self):
        self.assertGreater(heard_learn.score("Music um", "Music on"), heard_learn.score("Good day", "Good night"))
        self.assertGreater(heard_learn.score("Music um", "Music on"), heard_learn.MIN_SCORE)

    def test_fix_takes_a_neighbour_for_short_words(self):
        self.assertEqual(heard_learn.fix_for("Music um.", "Music on."), ("music um", "Music on"))
        self.assertEqual(heard_learn.fix_for("Livingroon lights on", "Livingroom lights on"), ("livingroon", "Livingroom"))
        self.assertEqual(heard_learn.fix_for("Jarvis, musician", "Music on"), ("musician", "Music on"))
        self.assertIsNone(heard_learn.fix_for("Music on", "Music on."))

    def test_meaning_words_and_dropped_words_are_no_fix(self):
        self.assertFalse(heard_learn._plausible("bedroom light on", "Bedroom lights off"))
        self.assertFalse(heard_learn._plausible("weather at", "Weather"))
        self.assertTrue(heard_learn._plausible("music um", "Music on"))


class Find(Base):
    def test_a_misheard_command_is_found(self):
        self.write(row(10, "Music um.", "llm:simple", ms=4672))
        found = heard_learn.find(14, NOW)
        self.assertEqual([(c["key"], c["meant"], c["target"]) for c in found], [("music um", "Music on", "Music on.")])
        self.assertEqual(found[0]["examples"][0]["ms"], 4672)

    def test_garble_and_real_questions_are_left_alone(self):
        self.write(row(10, "Prodez, Jawa, Strat.", "llm:simple"), row(9, "Good day.", "llm:simple"),
                   row(8, "What happened to the music?", "llm:smart"))
        self.assertEqual(self.keys(), {})

    def test_a_target_seen_once_proves_nothing(self):
        self.rows = [row(100, "Apply the rain.", "local:proactive")]
        self.write(row(10, "Apply the rules.", "llm:simple"))
        self.assertEqual(self.keys(), {})

    def test_words_also_said_otherwise_are_kept(self):
        self.write(row(10, "Music um.", "llm:simple"), row(5, "Play some music um something by Queen", "llm:simple"))
        self.assertEqual(self.keys(), {})

    def test_known_fix_or_work_is_skipped(self):
        heard_fix.PATH.write_text(json.dumps({"fixes": {"music um": "Music on"}}), encoding="utf-8")
        self.write(row(10, "Music um.", "llm:simple"))
        self.assertEqual(self.keys(), {})

    def test_a_local_repetition_lowers_the_bar_but_not_to_another_command(self):
        self.write(row(10, "Music all.", "llm:simple"), row(10, "Music on.", "local:music", seconds=20))
        found = heard_learn.find(14, NOW)
        self.assertEqual([(c["key"], c["retry"]) for c in found], [("music all", True)])
        self.write(row(10, "Stop the output.", "llm:simple"), row(10, "Music on.", "local:music", seconds=20))
        self.assertEqual(self.keys(), {})

    def test_old_rows_are_outside_the_window(self):
        self.write(row(20 * 24 * 60, "Music um.", "llm:simple"))
        self.assertEqual(self.keys(), {})


class ProposeAndApply(Base):
    def test_proposal_once_then_heard_json_on_yes(self):
        self.write(row(10, "Music um.", "llm:simple"))
        ids = heard_learn.propose(NOW)
        self.assertEqual(len(ids), 1)
        p = proposals.get(ids[0])
        self.assertEqual((p["kind"], p["payload"]["heard"], p["payload"]["meant"]), ("heard", "music um", "Music on"))
        self.assertIn("Music um.", p["why"])
        self.assertIn("“music um”", proposals.describe(p))
        self.assertEqual(heard_learn.propose(NOW), [])          # never asked twice
        reply = proposals.accept(ids[0])
        self.assertIn("Music on", reply)
        fixes = json.loads(heard_fix.PATH.read_text(encoding="utf-8"))["fixes"]
        self.assertEqual(fixes, {"males": "mails", "music um": "Music on"})
        self.assertEqual(heard_fix.fix("Music um, please"), "Music on, please")
        self.assertTrue(list(heard_fix.PATH.parent.glob(heard_fix.PATH.name + ".bak-*-learn")))

    def test_declined_stays_declined(self):
        self.write(row(10, "Music um.", "llm:simple"))
        pid = heard_learn.propose(NOW)[0]
        proposals.decline(pid)
        self.assertEqual(heard_learn.propose(NOW + 86400), [])
        self.assertNotIn("music um", json.loads(heard_fix.PATH.read_text(encoding="utf-8"))["fixes"])

    def test_at_most_a_few_a_night(self):
        heard_learn.MAX_PER_RUN, old = 1, heard_learn.MAX_PER_RUN
        try:
            self.write(row(10, "Music um.", "llm:simple"), row(9, "Favourite sons on.", "llm:simple"))
            self.assertEqual(len(heard_learn.propose(NOW)), 1)
            self.assertEqual(len(heard_learn.propose(NOW)), 1)  # the second the next night
        finally:
            heard_learn.MAX_PER_RUN = old

    def test_the_context_lists_every_open_proposal_newest_first(self):
        ids = [proposals.add("idea", f"Idea {i}", "Reason " + "very long " * 40, source=f"t{i}") for i in range(6)]
        for i, pid in enumerate(ids):                     # created within the same second: make the order explicit
            proposals._update(lambda items, pid=pid, i=i: [p.update(created=NOW + i) for p in items if p["id"] == pid])
        text = proposals.block()
        self.assertEqual([text.index(pid) for pid in reversed(ids)], sorted(text.index(pid) for pid in ids))
        self.assertIn("proposal_accept", text)            # the instruction at the end survives
        self.assertLess(len(text), 6 * 200 + 400)
        self.assertIn(" …", text)

    def test_apply_refuses_odd_payloads(self):
        self.assertIn("not a valid", heard_learn.apply({"heard": "a.*", "meant": "x"}))
        self.assertIn("not a valid", heard_learn.apply({"heard": "music on", "meant": "Music on"}))
        heard_learn.apply({"heard": "males", "meant": "mails"})
        self.assertEqual(json.loads(heard_fix.PATH.read_text(encoding="utf-8"))["fixes"], {"males": "mails"})


if __name__ == "__main__":
    unittest.main()
