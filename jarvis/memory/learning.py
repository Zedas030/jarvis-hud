"""
The router learns from the LLM — fewer tokens every week.

1. Aliases: when a switching request had to go to Claude ("Turn off the reading
   lamp in the study") and Claude switched exactly the device(s) with home_control,
   the wording is stored as a draft (config/learned.json → "drafts"). Once it
   recurred with the same devices, the router does it alone, in milliseconds, for
   0 tokens (skill_factory.py; the user chose this on 2026-11-23 instead of a card
   for every wording, JARVIS_SKILL_AUTO=0 brings the card back).

2. Words: his own words for what the router knows — "tunes" for "music",
   "favourite tunes" for "liked songs" (config/learned.json → "words"). Said
   by him ("noodling means music") it holds at once; noticed by Claude (tool
   learn_word) it holds from the second time. The router reads every request
   with them replaced (apply_words); what goes to Claude stays as he said it.
   "Forget that noodling means music" / skill_undo takes one back.

3. Report: logs/usage.jsonl tells which requests went to the LLM how often and
   at what cost. "Usage report" / "What have you learned?" answers locally;
   scripts/router_report.py prints the full list for tuning the rules.
"""
import collections
import json
import os
import pathlib
import re
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]      # the repository (this file: jarvis/<group>/)
PATH = pathlib.Path(os.environ.get("JARVIS_LEARNED", ROOT / "config" / "learned.json"))
USAGE = pathlib.Path(os.environ.get("JARVIS_USAGE_LOG", ROOT / "logs" / "usage.jsonl"))
_CACHE = {"mtime": None, "data": {}}
_SWITCH_WORDS = {"on", "off", "turn", "switch", "power", "shut", "set", "make", "please", "jarvis", "sir", "the",
                 "a", "an", "in", "at", "of", "can", "could", "you", "and", "now", "also", "too", "again", "my",
                 "activate", "deactivate", "enable", "disable"}


def key(n):
    """The device part of a command: 'please turn off the reading lamp in the study' -> 'lamp reading study'."""
    text = re.sub(r"['’]", "", (n or "").lower())
    text = apply_words(" " + re.sub(r"[^\w]+", " ", text).strip() + " ")
    return " ".join(sorted({w for w in text.split() if w not in _SWITCH_WORDS}))


# ── his own words ────────────────────────────────────────────
WORD_MIN_SEEN = int(os.environ.get("JARVIS_WORD_MIN_SEEN", "2"))
# words that carry the command itself: never learned as someone's private word for something else
_NO_WORD = _SWITCH_WORDS | {"not", "no", "none", "never", "dont", "yes", "i", "me", "mine", "it", "he", "she", "we",
                            "they", "what", "how", "where", "who", "why", "when", "is", "are", "mean", "means",
                            "louder", "quieter", "stop", "pause", "everything", "all", "to", "up", "down", "from",
                            "by", "with", "for", "or", "but", "then", "here", "there", "so", "that", "this"}
_WORD = re.compile(r"^\w+(?: \w+){0,2}$")


def _clean_word(text):
    text = re.sub(r"['’]", "", str(text or "").lower())
    return " ".join(re.sub(r"[^\w -]+", " ", text).replace("-", " ").split())


# his words known from the start; learned ones may override them
BUILTIN_WORDS = {"tunes": "music", "favourite tunes": "liked songs", "favorite tunes": "liked songs",
                 "fave tracks": "liked songs"}


def apply_words(n):
    """The request with his learned words replaced, as the router reads it: ' tunes on ' -> ' music on '.
    `n` is lower case with words between spaces (router._norm)."""
    if not n:
        return n
    words = {h: {"means": m} for h, m in BUILTIN_WORDS.items()}
    words.update(load().get("words") or {})
    for heard in sorted(words, key=len, reverse=True):          # a phrase before a word inside it
        means = (words[heard] or {}).get("means")
        if means:
            n = re.sub(r"(?<!\w)" + re.escape(heard).replace(r"\ ", " +") + r"(?!\w)", means, n)
    return n


def _word_ok(heard, means):
    if not (_WORD.match(heard or "") and _WORD.match(means or "")) or heard == means:
        return False
    if set(heard.split()) <= _NO_WORD or set(heard.split()) & {"not", "no", "none", "never", "dont"}:
        return False
    return heard not in means.split()                       # "music" → "music on" would grow forever


def teach_word(heard, means, how="said", example=""):
    """Learn that `heard` means `means`. how="said": he said so, it holds at once. Otherwise (Claude noticed it)
    a draft, which holds once the same pair came WORD_MIN_SEEN times. -> (state, English text);
    state is "active", "draft", "known" or "invalid"."""
    heard, means = _clean_word(heard), _clean_word(means)
    if not _word_ok(heard, means):
        return "invalid", "I will not learn that: only short words, nothing like “not” or “on”."
    data = dict(load())
    words = dict(data.get("words") or {})
    if (words.get(heard) or {}).get("means") == means:
        return "known", f"I know that already: “{heard}” means “{means}”."
    drafts = dict(data.get("word_drafts") or {})
    old = drafts.get(heard) or {}
    seen = (old.get("seen", 0) + 1) if old.get("means") == means else 1
    if how == "said" or seen >= WORD_MIN_SEEN:
        before = words.get(heard)
        words[heard] = {"means": means, "learned": time.strftime("%Y-%m-%d"), "how": how,
                        "example": (example or "")[:80]}
        drafts.pop(heard, None)
        data.update(words=words, word_drafts=drafts)
        _save(data)
        _word_history("activate", heard, before, words[heard])
        return "active", f"Remembered: “{heard}” means “{means}” to me."
    drafts[heard] = {"means": means, "seen": seen, "first": old.get("first") if seen > 1 else time.strftime("%Y-%m-%d"),
                     "example": (example or "")[:80]}
    data["word_drafts"] = drafts
    _save(data)
    return "draft", f"Noted: “{heard}” probably means “{means}”. The next time I will remember it."


def forget_word(heard):
    """-> English text. `heard` may also be a phrase around the word: "forget noodling" and "forget that noodling
    means music" alike."""
    heard = _clean_word(heard)
    data = dict(load())
    words = dict(data.get("words") or {})
    hit = [h for h in words if h == heard or (heard and re.search(r"(?<!\w)" + re.escape(h) + r"(?!\w)", heard))]
    if not hit:
        return None
    for h in hit:
        _word_history("forget", h, words.pop(h), None)
    data["words"] = words
    _save(data)
    return "Forgotten: " + ", ".join(f"“{h}”" for h in hit) + "."


def _word_history(action, heard, before, after):
    try:
        import skill_factory
        skill_factory._history(action, "word:" + heard, before, after)
    except Exception:  # noqa: BLE001 — the history is a record, not a condition
        pass


def load():
    try:
        mtime = PATH.stat().st_mtime
    except OSError:
        return {}
    if _CACHE["mtime"] != mtime:
        try:
            _CACHE.update(mtime=mtime, data=json.loads(PATH.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            _CACHE.update(mtime=mtime, data={})
    return _CACHE["data"]


def _save(data):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, PATH)
    _CACHE["mtime"] = None


def alias(n):
    """Entity ids learned for this wording, or []."""
    k = key(n)
    return list((load().get("aliases") or {}).get(k, {}).get("entities", [])) if k else []


def observe(message, tool_calls):
    """After an LLM turn: learn the wording if it was a plain switch of known devices.
    tool_calls: [(tool_name, args_dict)] in order."""
    calls = [(n.rsplit("__", 1)[-1], a or {}) for n, a in tool_calls]
    if not calls or any(n not in ("home_control", "home_states", "memory_search", "memory_read") for n, _ in calls):
        return None
    switches = [a for n, a in calls if n == "home_control"]
    services = {a.get("service") for a in switches}
    if not switches or len(services) != 1 or services - {"turn_on", "turn_off", "toggle"}:
        return None
    if any(a.get("data") for a in switches):
        return None                       # brightness etc.: the wording does not carry the value reliably
    n = (message or "").lower()
    if re.search(r"\?|\b(if|when|later|at \d|in \d|why|whether)\b", n) or len(n) > 90:
        return None
    k = key(n)
    if not k or len(k.split()) > 5:
        return None
    entities = sorted({a.get("entity_id") for a in switches if a.get("entity_id")})
    if not entities or len(entities) > 4:
        return None
    data = dict(load())
    active = (data.get("aliases") or {}).get(k)
    if active and sorted(active.get("entities", [])) == entities:
        return None                                     # already a live rule
    drafts = dict(data.get("drafts") or {})
    old = drafts.get(k) or {}
    same = sorted(old.get("entities", [])) == entities
    drafts[k] = {"entities": entities, "first": old.get("first") if same else time.strftime("%Y-%m-%d"),
                 "example": message[:80], "seen": (old.get("seen", 0) + 1) if same else 1,
                 "proposed": old.get("proposed") if same else None}
    data["drafts"] = drafts
    _save(data)
    try:
        import skill_factory
        skill_factory.draft_seen(k)
    except Exception:  # noqa: BLE001 — a proposal is a bonus, the draft is kept anyway
        pass
    return k


def note(k):
    """The HUD line after observe() kept wording `k`."""
    if (load().get("aliases") or {}).get(k):
        return f"Remembered: I can do “{k}” on my own from now on, without Claude"
    d = (load().get("drafts") or {}).get(k) or {}
    if d.get("proposed"):
        return f"Draft learned: “{k}” — waiting for your approval"
    return f"Draft learned: “{k}” — the next time I will remember it"


def choice(n):
    """Entities the user picked once when this wording was ambiguous ("the lamp"), or []."""
    k = key(n)
    return list((load().get("choices") or {}).get(k, {}).get("entities", [])) if k else []


def remember_choice(n, entities):
    """The user's answer to "Do you mean A or B?" — kept for the wording, no card needed: he said it."""
    k = key(n)
    if not k or not entities:
        return False
    data = dict(load())
    choices = dict(data.get("choices") or {})
    choices[k] = {"entities": sorted(entities), "example": (n or "").strip()[:80], "at": time.strftime("%Y-%m-%d")}
    data["choices"] = choices
    _save(data)
    return True


def forget(k):
    data = dict(load())
    al = dict(data.get("aliases") or {})
    if al.pop(k, None) is None:
        return False
    data["aliases"] = al
    _save(data)
    return True


# ── usage report ─────────────────────────────────────────────
def rows(days=7):
    cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - days * 86400))
    out = []
    try:
        with USAGE.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("at", "") >= cutoff:
                    out.append(r)
    except OSError:
        pass
    return out


def report(days=7):
    rs = rows(days)
    if not rs:
        return {"total": 0}
    local = [r for r in rs if str(r.get("route", "")).startswith(("local", "cache", "briefing-local"))]
    llm = [r for r in rs if r not in local]
    by_msg = collections.defaultdict(lambda: [0, 0])
    for r in llm:
        m = " ".join(re.sub(r"[^\w ]+", " ", (r.get("message") or "").lower()).split())[:60]
        by_msg[m][0] += 1
        by_msg[m][1] += r.get("total_in", 0) + r.get("output", 0)
    repeat = sorted(((m, c, t) for m, (c, t) in by_msg.items() if c >= 2), key=lambda x: -x[2])[:10]
    return {"total": len(rs), "local": len(local), "llm": len(llm),
            "tokens": sum(r.get("total_in", 0) + r.get("output", 0) for r in llm),
            "repeat": repeat, "aliases": len((load().get("aliases") or {})), "drafts": len(load().get("drafts") or {})}


def spoken_report(days=7):
    r = report(days)
    if not r.get("total"):
        return "I have no numbers on that yet, Sir."
    share = round(100 * r["local"] / r["total"])
    text = (f"In the last {days} days {r['total']} requests, {share} percent of them I handled myself. "
            f"{r['llm']} went to the language model, together about {round(r['tokens'] / 1000)} thousand tokens. "
            f"I know {r['aliases']} learned wordings"
            + (f", {r['drafts']} more are waiting as drafts for your approval." if r.get("drafts") else "."))
    if r["repeat"]:
        m, c, _ = r["repeat"][0]
        text += f" Most expensive repeat: “{m}”, {c} times."
    try:
        import token_budget
        budget = token_budget.spoken()
        if budget:
            text += " " + budget
    except Exception:  # noqa: BLE001 — the report must not fail on the budget
        pass
    try:
        import selfcheck
        n = len(selfcheck.misses(days))
        if n:
            text += f" {n} times you had to ask again right away — details with “How well did you do?”."
    except Exception:  # noqa: BLE001
        pass
    return text
