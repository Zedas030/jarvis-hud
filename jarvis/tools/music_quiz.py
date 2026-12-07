"""
Music quiz on the room's Sonos: "Jarvis, music quiz" — answered locally, 0 tokens.

The user, 2026-12-03 (from the idea list after the new living-room Sonos). Five songs from his liked songs,
each played for SNIPPET_S seconds from a bit into the song; he names the artist or the title
("Jarvis, Drake"), two tries per song, one point per song. The best game is kept as the record.

Why no question mark in the replies: a question opens the satellite's microphone by itself
(satellite_followup), and while it listens listen_duck turns the music down to a whisper — the song he
is meant to guess would be gone. He says "Jarvis, <hint>" instead.

Why no sonos.snapshot/restore around the game: HA keeps one snapshot per speaker, and sonos.guard_music
takes its own before every answer Jarvis says on a playing Sonos, so the quiz' snapshot would be the
quiz song by the end. Music that played before the game comes back as the liked songs (as "music on").

  handle(n)   start ("music quiz", "let's play a music quiz"), the record ("what is my quiz record"),
              and while a game runs: a guess, "again", "hint", "don't know"/"skip", "end the quiz"

  JARVIS_MUSIC_QUIZ            the record and the songs of the last games (logs/music_quiz.json)
  JARVIS_MUSIC_QUIZ_ROUNDS     5
  JARVIS_MUSIC_QUIZ_SNIPPET_S  20
"""
import difflib
import json
import os
import pathlib
import random
import re
import threading
import time
import unicodedata

import jarvis_log

log = jarvis_log.get(__name__)

ROOT = pathlib.Path(__file__).resolve().parents[2]
PATH = pathlib.Path(os.environ.get("JARVIS_MUSIC_QUIZ", ROOT / "logs" / "music_quiz.json"))
ROUNDS = int(os.environ.get("JARVIS_MUSIC_QUIZ_ROUNDS", "5") or 5)
SNIPPET_S = float(os.environ.get("JARVIS_MUSIC_QUIZ_SNIPPET_S", "20") or 20)
IDLE_S = 300            # nobody guessed for 5 min: the game ends quietly
RECENT_MAX = 60         # songs of the last games are not asked again soon
TRIES = 2
WORDS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")

_LOCK = threading.RLock()
_Q = {}                 # the running game, {} when none


# ── words ─────────────────────────────────────────────

_START = re.compile(r"\b(?:music ?quiz|song ?quiz|quiz (?:with|from|of) (?:music|songs|my liked songs|my favou?rite songs))\b"
                    r"|\b(?:play|start|do)\b.{0,20}\bquiz\b")
_RECORD = re.compile(r"\b(?:record|best score|personal best|highscore|high score)\b")
_END = re.compile(r"\b(?:end|stop|quit|cancel|finish)\b.{0,15}\b(?:quiz|game)\b"
                  r"|\b(?:quiz|game)\b.{0,15}\b(?:end|over|off|stop)\b"
                  r"|^\s*(?:end|stop|quit|cancel|enough|that's enough)\s*$")
_AGAIN = re.compile(r"\b(?:again|once more|one more time|repeat\w*|replay)\b")
_PASS = re.compile(r"\b(?:(?:i )?don'?t know|no idea|no clue|pass|skip\w*|give up|tell me|reveal\w*|"
                   r"next(?: song| one)?|whatever)\b")
_TIP = re.compile(r"\b(?:hint|tip|clue|help)\b")
# a house command said during a game is not a guess
_NOT_GUESS = re.compile(r"\b(?:light|lamp|heating|weather|what time|timer|alarm|tv|television|turn (?:on|off)|switch)\b")


def _fold(text):
    """lower case, no accents, no punctuation: "Beyoncé" == "beyonce", "J. Cole" == "j cole"."""
    t = unicodedata.normalize("NFKD", str(text or "").lower().replace("ß", "ss"))
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace("&", " and ").replace("$", "s")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def _clean_title(title):
    """"Song - Remastered 2011" / "Song (feat. X)" -> "Song"."""
    t = re.split(r"\s[-–]\s", str(title or ""))[0]
    return re.sub(r"\s*[\(\[].*?[\)\]]", "", t).strip() or str(title or "")


def _artists(artist):
    parts = re.split(r"\s*(?:,|&| feat\.? | ft\.? | x | and )\s*", str(artist or ""), flags=re.I)
    return [p for p in (x.strip() for x in parts) if p]


_KP = [("aehjouy", "0"), ("b", "1"), ("fvw", "3"), ("gkq", "4"), ("l", "5"), ("mn", "6"), ("r", "7"), ("sz", "8")]


def _koeln(word):
    """Kölner Phonetik (a German phonetic code): a speech recognition that writes a name as it sounds
    ("Drake" -> "Dreik") still gives the same code."""
    w = re.sub(r"[^a-z]", "", word)
    out = []
    for i, c in enumerate(w):
        prev, nxt = (w[i - 1] if i else ""), (w[i + 1] if i + 1 < len(w) else "")
        if c == "p":
            code = "3" if nxt == "h" else "1"
        elif c in "dt":
            code = "8" if nxt in "csz" else "2"
        elif c == "c":
            if i == 0:
                code = "4" if nxt in "ahkloqrux" else "8"
            else:
                code = "8" if prev in "sz" or nxt not in "ahkoqux" else "4"
        elif c == "x":
            code = "8" if prev in "ckq" else "48"
        elif c == "h":
            code = ""
        else:
            code = next((k for letters, k in _KP if c in letters), "")
        out.append(code)
    s = "".join(out)
    s = re.sub(r"(.)\1+", r"\1", s)
    return s[:1] + s[1:].replace("0", "") if s else ""


def _close(guess, answer):
    """Does the guess name `answer` (an artist or a title)? Spelling, a phonetic spelling by the speech
    recognition and a few extra words around it ("i think that's drake") are fine."""
    a = _fold(answer)
    g = _fold(guess)
    if not a or not g:
        return False
    if len(a) >= 3 and re.search(r"\b" + re.escape(a) + r"\b", g):
        return True
    aw, gw = a.split(), g.split()
    for k in {len(aw) - 1, len(aw), len(aw) + 1}:
        if k < 1:
            continue
        for i in range(max(1, len(gw) - k + 1)):
            part = " ".join(gw[i:i + k])
            if difflib.SequenceMatcher(None, part, a).ratio() >= 0.78:
                return True
            ka, kp = _koeln(a.replace(" ", "")), _koeln(part.replace(" ", ""))
            if len(a) >= 4 and ka == kp and (len(ka) >= 3 or difflib.SequenceMatcher(None, part, a).ratio() >= 0.6):
                return True
    return False


# ── record ────────────────────────────────────────────

def _load():
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data):
    try:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(PATH)
    except OSError as e:
        log.warning("music quiz save: %s", e)


# ── speaker ───────────────────────────────────────────

def _ha(path, body=None):
    import jarvis_mcp
    return jarvis_mcp._ha(path, body)


def _player(room):
    """The room's Sonos (HA player). The bathroom has none: the bedroom's next door."""
    import speakers
    for r in (room, "Bedroom" if (room or "").lower() in ("bath", "bathroom") else "", "Living Room" if not room else ""):
        if r:
            name, _, player = speakers.spotify_device(r)
            if player:
                return name, player
    return "", ""


def _state(player):
    try:
        return _ha(f"/api/states/{player}") or {}
    except Exception:  # noqa: BLE001
        return {}


def _tracks(player):
    import jarvis_mcp
    try:
        return jarvis_mcp._ha_liked_tracks(player)
    except Exception as e:  # noqa: BLE001
        log.warning("music quiz liked songs: %s", str(e)[:120])
        return []


def _speaking(player):
    try:
        import sonos
        return sonos.speaking(player)
    except Exception:  # noqa: BLE001
        return False


def _play(game, uri):
    """Starts `uri` on the Sonos, jumps into the song, notes artist/title from the player and pauses after
    SNIPPET_S. Runs in its own thread; a newer round or the end of the game cancels the pause."""
    import jarvis_mcp
    player = game["player"]
    rnd = game["round"]
    if not jarvis_mcp._sonos_start(player, [uri]):
        log.warning("music quiz: %s did not take %s", player, uri)
        return
    a = {}
    tid = uri.split(":")[-1]
    for i in range(20):
        time.sleep(0.5)
        st = _state(player)
        a = st.get("attributes") or {}
        # the old song may still be in the player's state for a moment: wait for this one's id (3 s at most)
        if st.get("state") == "playing" and a.get("media_title") and (tid in str(a.get("media_content_id") or "") or i >= 6):
            break
    with _LOCK:
        if _Q.get("id") != game["id"] or _Q.get("round") != rnd:
            return
        _Q["song"] = {"uri": uri, "artist": a.get("media_artist") or "", "title": a.get("media_title") or ""}
        _Q["ready"].set()
    dur = float(a.get("media_duration") or 0)
    at = min(60.0, max(20.0, dur * 0.3)) if dur > 60 else 0.0       # past the intro, before the end
    if at:
        try:
            _ha("/api/services/media_player/media_seek", {"entity_id": player, "seek_position": at})
        except Exception:  # noqa: BLE001
            pass
    _pause_later(game["id"], rnd, SNIPPET_S)


def _pause_later(gid, rnd, seconds):
    def run():
        time.sleep(seconds)
        with _LOCK:
            if _Q.get("id") != gid or _Q.get("round") != rnd or _Q.get("open") is False:
                return
            player = _Q["player"]
        try:
            _ha("/api/services/media_player/media_pause", {"entity_id": player})
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=run, daemon=True, name="music-quiz-pause").start()


def _after_reply(gid, fn, extra_s=1.5):
    """fn() once Jarvis has finished the answer on the Sonos (and guard_music is done with it)."""
    def run():
        time.sleep(2.0)                         # the answer has not started yet
        deadline = time.time() + 40
        with _LOCK:
            player = _Q.get("player", "")
        while time.time() < deadline and player and _speaking(player):
            time.sleep(0.3)
        time.sleep(extra_s)
        with _LOCK:
            if _Q.get("id") != gid:
                return
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            log.warning("music quiz: %s", str(e)[:160])
    threading.Thread(target=run, daemon=True, name="music-quiz-next").start()


def _idle_check(gid, stamp):
    def run():
        time.sleep(IDLE_S)
        with _LOCK:
            if _Q.get("id") != gid or _Q.get("touched") != stamp:
                return
        log.info("music quiz: nothing heard for %d min, game over", IDLE_S // 60)
        _finish(quiet=True)
    threading.Thread(target=run, daemon=True, name="music-quiz-idle").start()


def _touch():
    stamp = time.time()
    _Q["touched"] = stamp
    _idle_check(_Q["id"], stamp)


# ── game ──────────────────────────────────────────────

def active():
    with _LOCK:
        return bool(_Q) and not _Q.get("done") and time.time() - _Q.get("touched", 0) < IDLE_S


def _next_round():
    with _LOCK:
        if not _Q:
            return
        _Q["round"] += 1
        _Q["tries"] = 0
        _Q["song"] = None
        _Q["open"] = True
        _Q["ready"] = threading.Event()
        uri = _Q["songs"][_Q["round"] - 1]
        game = dict(_Q)
    threading.Thread(target=_play, args=(game, uri), daemon=True, name="music-quiz-play").start()


def start(n):
    import whereabouts
    if active():
        with _LOCK:
            return f"The quiz is already running, Sir: song {_word(_Q['round'])} of {ROUNDS}, {_points(_Q['score'])}."
    room, player = _player(whereabouts.room() or "")
    if not player:
        return "For the music quiz I need a Sonos in your room, Sir. Go to the living room or the bedroom."
    tracks = _tracks(player)
    if len(tracks) < ROUNDS:
        return "I could not get your liked songs through Home Assistant just now, Sir. No quiz this time."
    data = _load()
    recent = set(data.get("recent") or [])
    fresh = [t for t in tracks if t not in recent]
    pool = fresh if len(fresh) >= ROUNDS else tracks
    songs = random.sample(pool, ROUNDS)
    st = _state(player)
    with _LOCK:
        _Q.clear()
        _Q.update(id=f"{time.time():.3f}", room=room, player=player, songs=songs, round=0, score=0, tries=0,
                  song=None, open=True, ready=threading.Event(), log=[],
                  was_playing=st.get("state") == "playing")
        _touch()
        gid = _Q["id"]
    data["recent"] = ((data.get("recent") or []) + songs)[-RECENT_MAX:]
    _save(data)
    _after_reply(gid, _next_round, extra_s=0.5)
    rec = data.get("best")
    rec_text = f" Your record: {rec} of {ROUNDS}." if rec is not None else ""
    return (f"Music quiz, Sir! {ROUNDS} songs from your liked songs, {int(SNIPPET_S)} seconds each.{rec_text} "
            "Say Jarvis and the artist or the title. Here comes song one.")


def _word(i):
    return WORDS[i - 1] if 1 <= i <= len(WORDS) else str(i)


def _points(score):
    return "one point" if score == 1 else f"{score} points"


def _song_text(song):
    if not song or not (song.get("title") or song.get("artist")):
        return "I could not read the title."
    return f"“{_clean_title(song['title'])}” by {song['artist'] or 'unknown'}."


def _wait_song():
    with _LOCK:
        ev = _Q.get("ready")
    if ev:
        ev.wait(6)
    with _LOCK:
        return _Q.get("song")


def _close_round(prefix):
    """The song is over (right, given up, two misses): next song or the end of the game."""
    with _LOCK:
        _Q["open"] = False
        last = _Q["round"] >= ROUNDS
        gid = _Q["id"]
    if last:
        return prefix + " " + _finish()
    _after_reply(gid, _next_round)
    with _LOCK:
        return f"{prefix} On to song {_word(_Q['round'] + 1)}."


def guess(n):
    song = _wait_song()
    with _LOCK:
        if not _Q.get("open"):
            return "One moment, Sir, the next song is coming."
        _touch()
    if not song:
        return "The Sonos is not telling me what is playing, Sir. Say “skip” for the next song."
    hit = any(_close(n, a) for a in _artists(song["artist"]) + [song["artist"]]) or \
        _close(n, _clean_title(song["title"]))
    with _LOCK:
        if hit:
            _Q["score"] += 1
            _Q["log"].append(True)
            return _close_round(random.choice(("Correct, Sir!", "Got it!", "Spot on, Sir!", "Exactly!"))
                                + " " + _song_text(song))
        _Q["tries"] += 1
        if _Q["tries"] < TRIES:
            return random.choice(("Not quite. One more try.", "No, Sir. You have one more.",
                                  "Close, perhaps. One more try."))
        _Q["log"].append(False)
    return _close_round("Not quite, Sir. That was " + _song_text(song))


def give_up():
    song = _wait_song()
    with _LOCK:
        if not _Q.get("open"):
            return "The next song is coming, Sir."
        _touch()
        _Q["log"].append(False)
    return _close_round("That was " + _song_text(song))


def again():
    with _LOCK:
        if not _Q.get("open") or not _Q.get("song"):
            return "One moment, Sir, the song is coming."
        _touch()
        game = dict(_Q)
    _after_reply(game["id"], lambda: _replay(game), extra_s=0.3)
    return "Once more."


def _replay(game):
    player, rnd = game["player"], game["round"]
    _ha("/api/services/media_player/media_play", {"entity_id": player})
    _pause_later(game["id"], rnd, SNIPPET_S)


def tip():
    song = _wait_song()
    with _LOCK:
        if not _Q.get("open") or not song:
            return "In a moment, Sir, the song is still loading."
        _touch()
    artist = (_artists(song.get("artist")) or [""])[0]
    if not artist:
        return "I have no hint for this one, Sir."
    words = len(artist.split())
    return f"The artist starts with {artist[0].upper()}" + (f" and has {words} words in the name." if words > 1 else ".")


def _finish(quiet=False):
    """Ends the game: the result, the record, and the music that played before comes back."""
    with _LOCK:
        if not _Q:
            return ""
        score, played = _Q["score"], len(_Q["log"])
        room, player, was = _Q["room"], _Q["player"], _Q["was_playing"]
        gid = _Q["id"]
        _Q["open"] = False
        _Q["done"] = True
    data = _load()
    best = data.get("best")
    record = played >= ROUNDS and (best is None or score > best)
    if played >= ROUNDS:
        data["games"] = int(data.get("games") or 0) + 1
        data["last"] = {"score": score, "at": time.strftime("%Y-%m-%d %H:%M")}
        if record:
            data["best"] = score
            data["best_at"] = time.strftime("%Y-%m-%d")
        _save(data)

    def back():
        with _LOCK:
            if _Q and _Q.get("id") != gid:
                return                          # a new game started meanwhile: leave its speaker alone
            _Q.clear()
        try:
            _ha("/api/services/media_player/media_pause", {"entity_id": player})
        except Exception:  # noqa: BLE001
            pass
        if was:
            import jarvis_mcp
            jarvis_mcp._music_liked(room)

    if quiet:
        back()
        return ""
    _after_reply(gid, back, extra_s=1.0)
    if played < ROUNDS:
        return f"Quiz ended, Sir. {_points(score)} from {played} songs." + (" Your music will be back in a moment." if was else "")
    text = f"That's it! Final score: {score} of {ROUNDS}."
    if record and best is not None:
        text += f" New record, Sir! It was {best} before."
    elif record:
        text += " That is your first record."
    elif score == best:
        text += " Record equalled!"
    else:
        text += f" Your record stays at {best} of {ROUNDS}."
    if score == ROUNDS:
        text += " All correct, impressive."
    return text + (" Your music will be back in a moment." if was else "")


def record_text():
    data = _load()
    if data.get("best") is None:
        return "You have not finished a music quiz yet, Sir. Say “music quiz”."
    games = int(data.get("games") or 0)
    return (f"Your music quiz record: {data['best']} of {ROUNDS}, set on "
            f"{_date(data.get('best_at'))}. You have played {games} {'game' if games == 1 else 'games'}.")


def _date(iso):
    try:
        y, m, d = str(iso).split("-")
        return f"{('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December')[int(m) - 1]} {int(d)}"
    except (ValueError, IndexError):
        return "an earlier day"


def handle(n):
    n = f" {str(n or '').strip()} "
    if active():
        if _END.search(n):
            return _finish()
        if _RECORD.search(n):
            return record_text()
        if _START.search(n):
            return start(n)
        if _TIP.search(n):
            return tip()
        if _AGAIN.search(n):
            return again()
        if _PASS.search(n):
            return give_up()
        if len(n.split()) <= 7 and not _NOT_GUESS.search(n):
            return guess(n)
        return None
    if _START.search(n):
        if _RECORD.search(n) and not re.search(r"\b(?:play|start|do)\b", n):
            return record_text()
        return start(n)
    if _RECORD.search(n) and re.search(r"\bquiz\b", n):
        return record_text()
    return None


def reset():
    """For the tests."""
    with _LOCK:
        _Q.clear()
