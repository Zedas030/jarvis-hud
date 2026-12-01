"""memory_vec: meaning search next to the word index — Ollama faked by a tiny bag-of-meanings model."""
import isolate  # noqa: F401  (must come first)
import os
import shutil
import unittest
from unittest import mock

import memory
import memory_index as mi
import memory_vec as mv

# words with the same meaning share an axis: the fake model "knows" that golf practice and golf belong together
AXES = [("golf", "driving range", "tee shot", "handicap"), ("back", "bend", "spine"),
        ("food", "pizza", "favourite dish", "hungry"), ("light", "lamp"), ("weather", "rain")]


def fake_embed(texts, query=False, timeout=60):
    out = []
    for t in texts:
        low = t.lower()
        v = [float(sum(low.count(w) for w in axis)) for axis in AXES] + [0.05]
        out.append(v)
    return out


def write(rel, text):
    p = memory.VAULT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


DIARY = ("---\ntype: conversation\nupdated: 2026-01-05\n---\n\n# Conversation 2026-01-05\n\n"
         "**09:12 · Sir:** It pulls again down there when I bend over\n\n**Jarvis:** Get well soon, Sir.\n"
         "\n**09:20 · Sir:** (work topic, not logged)\n\n**Jarvis:** (not logged)\n")


class Base(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(memory.VAULT, ignore_errors=True)
        for p in (mi.PATH, mv.PATH):
            if not any(d.name.startswith("jarvis-test-") for d in p.resolve().parents):
                raise RuntimeError(f"{p} is not in a test folder — real data at risk")
            try:
                os.remove(p)
            except OSError:
                pass
        mi._LAST["scan"] = 0.0
        mv._CACHE.update(key=None, meta=[], mat=None)
        self.patches = [mock.patch.object(mv, "ENABLED", True), mock.patch.object(mv, "embed", side_effect=fake_embed)]
        self.embed = [p.start() for p in self.patches][1]
        write("Memories/Golf.md", "---\ntype: memory\n---\n\n# Golf\n\n- Handicap 18, tee shot still shaky\n")
        write("Memories/Preferences.md", "---\ntype: memory\n---\n\n# Preferences\n\n- Favourite dish pizza\n")
        write("Conversations/Conversation 2026-01-05.md", DIARY)

    def tearDown(self):
        for p in self.patches:
            p.stop()


class Sync(Base):
    def test_everything_is_embedded_once(self):
        self.assertEqual(mv.sync(), (3, 0, 0))                 # two notes, one exchange (work stays out)
        self.assertEqual(mv.stats(), {"note": 2, "turn": 1})
        calls = self.embed.call_count
        self.assertEqual(mv.sync(), (0, 0, 0))                 # nothing new: no model call
        self.assertEqual(self.embed.call_count, calls)

    def test_a_changed_note_is_replaced(self):
        mv.sync()
        p = write("Memories/Golf.md", "---\ntype: memory\n---\n\n# Golf\n\n- Handicap 17 since October\n")
        os.utime(p, (p.stat().st_atime, p.stat().st_mtime + 5))
        mi._LAST["scan"] = 0.0
        self.assertEqual(mv.sync(), (1, 1, 0))

    def test_ollama_away_costs_nothing(self):
        self.embed.side_effect = OSError("connection refused")
        with self.assertRaises(OSError):
            mv.sync()
        self.assertEqual(mv.search("driving range"), [])

    def test_off_means_off(self):
        with mock.patch.object(mv, "ENABLED", False):
            self.assertEqual(mv.sync(), (0, 0, 0))
            self.assertEqual(mv.search("driving range"), [])


class Search(Base):
    def test_meaning_without_the_same_word(self):
        mv.sync()
        hits = mv.search("How did it go at the driving range?", min_score=0.3)
        self.assertEqual(hits[0]["title"], "Golf")
        self.assertEqual(mv.search("What did I say about my spine?", min_score=0.3)[0]["kind"], "turn")

    def test_noise_stays_out(self):
        mv.sync()
        self.assertEqual(mv.search("tax return"), [])

    def test_long_notes_are_cut_into_paragraphs(self):
        body = "\n\n".join(f"- Paragraph {i} " + "word " * 40 for i in range(8))
        pieces = mv._pieces("Long", body, "note")
        self.assertGreater(len(pieces), 2)
        self.assertTrue(all(len(p) <= mv.CHUNK for p in pieces))
        self.assertEqual(mv._pieces("Conversation", "User: x" * 500, "turn")[0], ("User: x" * 500)[:mv.TURN_CHARS])


class Describe(Base):
    def test_memory_search_merges_words_and_meaning(self):
        mv.sync()
        text = mi.describe("driving range pizza")
        self.assertIn("· Golf:", text)                        # by meaning only: no "driving range" in the note
        self.assertIn("· Preferences:", text)                   # by word and by meaning

    def test_words_alone_when_the_model_is_away(self):
        mv.sync()
        self.embed.side_effect = OSError("down")
        self.assertIn("· Preferences:", mi.describe("pizza"))
        self.assertNotIn("Golf", mi.describe("pizza"))


if __name__ == "__main__":
    unittest.main()
