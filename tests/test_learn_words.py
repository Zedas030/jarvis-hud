"""
His own words (learning.teach_word / apply_words): "tunes" for "music". Said by him it holds at once,
noticed by Claude from the second time. No Home Assistant, nothing is switched.

    .venv\\Scripts\\python.exe -m unittest tests.test_learn_words -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from isolate import TMP  # noqa: E402,F401  (must come before any Jarvis module)

import jarvis_mcp      # noqa: E402
import learning        # noqa: E402
import policy          # noqa: E402
import skill_factory as sf   # noqa: E402


class Words(unittest.TestCase):
    def setUp(self):
        for p in (learning.PATH, sf.HISTORY):
            if p.exists():
                p.unlink()
        learning._CACHE["mtime"] = None

    def test_said_holds_at_once(self):
        state, text = learning.teach_word("Noodling", "Music", how="said")
        self.assertEqual(state, "active")
        self.assertIn("Remembered", text)
        self.assertEqual(learning.apply_words(" turn the noodling on "), " turn the music on ")

    def test_claude_needs_it_twice(self):
        self.assertEqual(learning.teach_word("Noodling", "Music", how="claude")[0], "draft")
        self.assertEqual(learning.apply_words(" noodling on "), " noodling on ")
        self.assertEqual(learning.teach_word("noodling", "music", how="claude")[0], "active")
        self.assertEqual(learning.apply_words(" noodling on "), " music on ")
        self.assertEqual(learning.teach_word("noodling", "music", how="claude")[0], "known")

    def test_a_different_meaning_starts_again(self):
        learning.teach_word("noodling", "music", how="claude")
        self.assertEqual(learning.teach_word("noodling", "radio", how="claude")[0], "draft")
        self.assertEqual(learning.load()["word_drafts"]["noodling"]["seen"], 1)

    def test_builtin_tunes(self):
        self.assertEqual(learning.apply_words(" tunes on "), " music on ")
        self.assertEqual(learning.apply_words(" play my favourite tunes "), " play my liked songs ")

    def test_whole_words_and_phrases(self):
        learning.teach_word("the light upstairs", "ceiling lamp", how="said")
        learning.teach_word("upstairs", "hallway", how="said")
        self.assertEqual(learning.apply_words(" turn the light upstairs on "), " turn ceiling lamp on ")
        self.assertEqual(learning.apply_words(" upstairsish "), " upstairsish ")

    def test_refuses_command_words(self):
        for heard, means in (("not", "indeed"), ("don't", "do"), ("on", "off"), ("i", "you"), ("music", "music on"),
                             ("a very long sentence with many words", "x"), ("", "music")):
            self.assertEqual(learning.teach_word(heard, means, how="said")[0], "invalid", heard)
        self.assertNotIn("words", learning.load())

    def test_forget_and_undo(self):
        learning.teach_word("noodling", "music", how="said")
        self.assertIn("Forgotten", learning.forget_word("noodling"))
        self.assertEqual(learning.apply_words(" noodling "), " noodling ")
        self.assertIsNone(learning.forget_word("noodling"))
        learning.teach_word("noodling", "music", how="said")
        self.assertIn("Forgotten", sf.undo("the thing with the noodling"))

    def test_listing_shows_words(self):
        learning.teach_word("noodling", "music", how="said")
        learning.teach_word("tinkling", "music", how="claude")
        text = sf.listing()
        self.assertIn("“noodling” means “music”", text)
        self.assertIn("word draft", text)

    def test_tool(self):
        self.assertEqual(policy.action_class("learn_word"), policy.LIMITED_WRITE)
        self.assertIn("learn_word", jarvis_mcp.GROUPS["memory"])
        self.assertIn("learn_word", {t["name"] for t in jarvis_mcp.TOOLS})


if __name__ == "__main__":
    unittest.main()
