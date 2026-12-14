"""
Learning from false wake-ups: "Jarvis" said a second time right after a satellite woke up (the user, 2026-11-26).

  Until 2026-11-27 a bare "stop" counted as well (2026-11-22: "then I say stop"). Since then "stop" only
  cancels, input or answer: "When I say stop, I simply want the input to be cancelled" — a wake-up
  the user called himself and then thought better of is no mistake. Old "stop" lines stay in the log, unread.

The satellites (Voice PE, ReSpeaker) detect "Jarvis" on the device (microWakeWord): no score and no audio of
the moment itself ever reaches Home Assistant, only "the satellite is listening" and then what it heard after.
So a wake-up is judged by what follows it:

  again     "Jarvis" said a second time while the satellite listens (the user, 2026-11-26: "whenever I see it
            turn blue, I say the name again and then it stops"). The firmware of both satellites stops the
            run on a second wake word (voice_assistant.stop): Home Assistant goes from
            "listening" straight back to "idle", no audio ever reaches Jarvis, and its pipeline run shows
            stt-vad-start without stt-end -> confirmed. A request that is only the name ("Jarvis.") is the same.
            The same jump with no speech at all is the firmware's 5-s timeout                -> silent, suspected
  button    the button on the satellite pressed while it listens (the user, 2026-12-08: "a press on the button
            should tell it that it was a false trigger"). Both firmwares stop the run on a single press
            (voice_assistant.stop), exactly like a second "Jarvis": "listening" -> "idle", nothing reaches Jarvis.
            Told apart from the timeout by time: Home Assistant's run ends after 5.0 s on the timeout, earlier
            when it was stopped on the device without speech (BUTTON_S)                 -> confirmed.
            A press while someone speaks (TV) cannot be told from a second "Jarvis": logged as "again".
  silent    nobody said anything until the satellite gave up (5 s)        -> suspected
  ignored   words not meant for Jarvis (the model answered remote_ask.IGNORE) -> suspected
  marked    afterwards, with the next request: "Jarvis, false alarm" / "That was a false trigger" (the user,
            2026-11-23) — the wake-up before this one was false, whatever followed it -> confirmed
  A "stop" ("stop it", "never mind") is never recorded: it cancels what was asked or what Jarvis says. Only
  when the model found the words before it not meant for Jarvis (TV, then "Stop!") is it "ignored".
  A second "Jarvis" that cut off an answer (satellite_quiet stopped something) is a real stop, not recorded.
  A microphone Jarvis opened himself for a question back (satellite_followup) was no wake-up at all.

What is kept per false wake-up (JARVIS_WAKE_LEARN_LOG, one JSON line; never the words):
  time, satellite, room, the wake word sensitivity set in HA, what was playing (TV/music/PC sound), seconds
  until the stop, and for "again"/"silent"/"marked" the audio as WAV in JARVIS_WAKE_LEARN_DIR:
    *-after.wav    what the satellite heard after it woke (the room going on, then "Jarvis")
    *-trigger.wav  the last seconds before the wake-up from the PC's microphone, when the satellite stands in
                   the PC's room — the sound that set it off, through another microphone
  Nothing is stored for "ignored" (it may be a conversation).

What is learned from it:
  1. Sensitivity: JARVIS_WAKE_LEARN_PROPOSE confirmed false wake-ups of one satellite within a week (counted
     since the sensitivity was last changed) -> a proposal to set that satellite one step less sensitive. A
     background job never changes anything itself (CLAUDE.md): the user accepts it on a card (proposals.py).
  2. The model: scripts/wake_negatives.py copies the clips into the wake word training set as counter-examples.

  JARVIS_WAKE_LEARN            1 (default) / 0 = off
  JARVIS_WAKE_LEARN_WINDOW_S   30 — what follows a wake-up within this time belongs to it
  JARVIS_WAKE_LEARN_PROPOSE    3 — confirmed false wake-ups per satellite and week before the proposal
  JARVIS_WAKE_LEARN_PC_ROOM    living room — the room the PC's microphone hears (comma list; matched against the
                               satellite's area and its entity id, "_" counts as a space)
  JARVIS_WAKE_LEARN_KEEP       300 — newest clips kept
  JARVIS_WAKE_LEARN_MARK_S     600 — how far back "false alarm" reaches for the wake-up it means
"""
import json
import os
import pathlib
import re
import threading
import time

import jarvis_log

log = jarvis_log.get(__name__)

ROOT = pathlib.Path(__file__).resolve().parents[2]
ENABLED = os.environ.get("JARVIS_WAKE_LEARN", "1").strip().lower() not in ("0", "false", "no", "off")
LOG = pathlib.Path(os.environ.get("JARVIS_WAKE_LEARN_LOG", ROOT / "logs" / "wake_false.jsonl"))
CLIPS = pathlib.Path(os.environ.get("JARVIS_WAKE_LEARN_DIR", ROOT / "logs" / "wake_false"))
WINDOW_S = float(os.environ.get("JARVIS_WAKE_LEARN_WINDOW_S", "30"))
PROPOSE_N = int(os.environ.get("JARVIS_WAKE_LEARN_PROPOSE", "3") or 0)
PC_ROOMS = [w.strip().lower() for w in os.environ.get("JARVIS_WAKE_LEARN_PC_ROOM", "living room").replace("_", " ").split(",")
            if w.strip()]
KEEP = int(os.environ.get("JARVIS_WAKE_LEARN_KEEP", "300"))
MARK_S = float(os.environ.get("JARVIS_WAKE_LEARN_MARK_S", "600"))
DAYS = 7
RING_S = 6               # the PC microphone's last seconds, kept in memory only (voice_engine.Session.recent)
OPENED_S = 8.0           # listening this soon after Jarvis opened the microphone himself is no wake-up
HUSH_WAIT_S = 3.0        # satellite_quiet's thread says what it stopped; the stop word arrives later than that
RATE = 16000
LEVELS = ["Very sensitive", "Moderately sensitive", "Slightly sensitive"]
LEVEL_TEXT = {"Very sensitive": "very sensitive", "Moderately sensitive": "medium", "Slightly sensitive": "slightly sensitive"}
SENSITIVITY = re.compile(r"^select\.[a-z0-9_]+_wake_word_sensitivity$")
KIND_TEXT = {"stop": "stop", "again": "“Jarvis” again", "silent": "nothing said", "ignored": "not meant for me",
             "marked": "reported afterwards", "voice": "somebody else's voice", "button": "button pressed"}
TIMEOUT_S = (4.6, 6.5)   # the firmware's no-speech stop (5 s after listening began), as Jarvis sees it
BUTTON_S = 4.3           # stopped on the device without speech before this (HA run, else as Jarvis saw it): the button
NAME_ONLY = re.compile(r"^ (?:(?:hey|hi|hello|ok|okay|oh|ah|no|nope) )*(?:jarvis )+$")
LAST_N = 3               # finished wake-ups kept in memory (with their audio) for a later "false alarm"

_LOCK = threading.Lock()
_PENDING = {}            # satellite -> the wake-up still waiting for what follows
_OPENED = {}             # satellite -> when Jarvis opened its microphone himself
_LAST = []               # finished wake-ups, oldest first: what a later "false alarm" can still point at


# ── what the hooks report ─────────────────────────────────────
def opened(satellite, now=None):
    """satellite_followup: Jarvis opens this microphone himself, without a wake word."""
    with _LOCK:
        _OPENED[satellite] = time.time() if now is None else now
        _done(_PENDING.pop(satellite, None))


def woke(satellite, now=None):
    """satellite_quiet: this satellite just started listening. Called in the HA event loop: no waiting here."""
    if not ENABLED or not satellite:
        return None
    now = time.time() if now is None else now
    with _LOCK:
        if now - _OPENED.get(satellite, 0.0) < OPENED_S:
            _done(_PENDING.pop(satellite, None))
            return None
    p = {"satellite": satellite, "at": now, "stopped": None, "hush": threading.Event(), "pcm": b"",
         "heard_at": None, "ring": _safe(_pc_ring, b""), "context": _safe(lambda: _context(satellite), {})}
    with _LOCK:
        _done(_PENDING.get(satellite))
        _PENDING[satellite] = p
    return p


def _done(p, entry=None):
    """A wake-up whose request is over. Caller holds _LOCK."""
    if not p or p.get("done"):
        return
    p["done"], p["entry"] = True, entry
    _LAST.append(p)
    del _LAST[:-LAST_N]


def hushed(satellite, stopped):
    """satellite_quiet: what the wake-up stopped ([] = Jarvis was silent)."""
    with _LOCK:
        p = _PENDING.get(satellite)
    if p:
        p["stopped"] = list(stopped or [])
        p["hush"].set()


def _newest(now):
    with _LOCK:
        live = [p for p in _PENDING.values() if now - p["at"] <= WINDOW_S]
        for sat in [s for s, p in _PENDING.items() if now - p["at"] > WINDOW_S]:
            _done(_PENDING.pop(sat, None))
    return max(live, key=lambda p: p["at"]) if live else None


def heard(pcm, text, now=None, foreign=False):
    """remote_ask.hear: the audio a satellite sent and what Whisper made of it. `foreign`: someone spoke, but
    not the user (voice_match) — the TV that woke the satellite, most likely."""
    if not ENABLED:
        return None
    now = time.time() if now is None else now
    p = _newest(now)
    if not p or p["heard_at"] is not None:
        return None
    p["pcm"], p["heard_at"] = bytes(pcm or b""), now
    if str(text or "").strip():
        return None
    with _LOCK:
        _PENDING.pop(p["satellite"], None)
    # a real stop: the user woke Jarvis to shut him up and needed no word for it
    entry = None if _real_stop(p) else record(p, "voice" if foreign else "silent", False, now)
    with _LOCK:
        _done(p, entry)
    return entry


def asked(text, status, now=None):
    """remote_ask.ask: the request that followed a wake-up and how it ended (quiet, ignored, ok, ...)."""
    if not ENABLED:
        return None
    now = time.time() if now is None else now
    p = _newest(now)
    if not p:
        return None
    with _LOCK:
        _PENDING.pop(p["satellite"], None)
    if is_mark(text):
        return None                      # "false alarm" itself is no wake-up a second "false alarm" could mean
    entry = None
    if status not in ("quiet", "ignored"):
        pass                             # a real request: the wake-up was wanted (unless "false alarm" follows)
    elif is_name(text):
        if not _real_stop(p):
            entry = record(p, "again", p["stopped"] is not None, now)
    elif is_stop(text) and status != "ignored":
        pass                             # "stop" only cancels: a change of mind, the wake-up was wanted (2026-11-27)
    elif status == "ignored":
        entry = record(p, "ignored", False, now)
    with _LOCK:
        _done(p, entry)
    return entry


def _real_stop(p):
    """The wake-up stopped something Jarvis was saying: Jarvis was interrupted on purpose."""
    p["hush"].wait(HUSH_WAIT_S if p["stopped"] is None else 0)
    return bool(p["stopped"])


def _whole_and_last(text):
    import router
    text = str(text or "").strip()
    last = [s for s in re.split(r"[.!?]+", text) if s.strip()][-1:] or [""]
    return router._norm(text), router._norm(last[0])


def is_name(text):
    """The utterance, or its last sentence after the TV's words, is only the name: "Jarvis." / "… Jarvis!"."""
    return any(bool(NAME_ONLY.match(t)) for t in _whole_and_last(text))


def is_stop(text):
    """The utterance, or its last sentence after the TV's words, is nothing but a stop word or the name."""
    import router
    return any(bool(router.STOP_TALK.match(t)) or bool(NAME_ONLY.match(t)) for t in _whole_and_last(text))


def ended(satellite, now=None, spoke=None, secs=None):
    """satellite_quiet: the satellite went from "listening" straight back to "idle" — it stopped by itself and
    sent nothing to hear: a second "Jarvis" or its button (confirmed) or the 5-s timeout with nobody speaking
    (suspected). `spoke`/`secs` (tests): whether Home Assistant's VAD heard speech and how long its run took;
    spoke None = ask Home Assistant. Runs in a thread."""
    if not ENABLED or not satellite:
        return None
    now = time.time() if now is None else now
    with _LOCK:
        p = _PENDING.get(satellite)
        if not p or p["heard_at"] is not None or now - p["at"] > WINDOW_S:
            return None
        _PENDING.pop(satellite, None)
    entry = None
    if not _real_stop(p):                # a wake-up that cut off an answer: ending it was the point
        if spoke is None:
            spoke, secs = _safe(lambda: _run_debug(p["at"]), (None, None))
        took = now - p["at"]
        if spoke is None:                # Home Assistant could not say: the timeout ends at a fixed time
            spoke = not (TIMEOUT_S[0] <= took <= TIMEOUT_S[1])
        p["heard_at"] = now
        if spoke:
            entry = record(p, "again", True, now)
        elif (took if secs is None else secs) < BUTTON_S:
            entry = record(p, "button", True, now)      # no speech, ended before the timeout: the button
        else:
            entry = record(p, "silent", False, now)
    with _LOCK:
        _done(p, entry)
    return entry


def _run_debug(at):
    """Home Assistant's debug record of the pipeline run that started at `at` (epoch s) -> (spoke, secs):
    spoke True = its VAD heard speech and the run ended without a transcript (stopped on the device), False = no
    speech, None = not found; secs = run-start to run-end (None = unknown)."""
    import datetime
    import ha_events
    from websockets.sync.client import connect
    if not ha_events.HA_URL or not ha_events.HA_TOKEN:
        return None, None
    with connect(ha_events._ws_url(), open_timeout=5, close_timeout=2, max_size=16 * 1024 * 1024) as ws:
        json.loads(ws.recv(timeout=5))
        ws.send(json.dumps({"type": "auth", "access_token": ha_events.HA_TOKEN}))
        if json.loads(ws.recv(timeout=5)).get("type") != "auth_ok":
            return None, None
        seq = [0]

        def call(msg):
            seq[0] += 1
            ws.send(json.dumps(dict(msg, id=seq[0])))
            while True:
                r = json.loads(ws.recv(timeout=5))
                if r.get("id") == seq[0]:
                    return r.get("result") or {}

        def ts(iso):
            d = datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
            return (d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)).timestamp()

        best = None
        for pl in call({"type": "assist_pipeline/pipeline/list"}).get("pipelines") or []:
            for run in (call({"type": "assist_pipeline/pipeline_debug/list", "pipeline_id": pl["id"]})
                        .get("pipeline_runs") or [])[-5:]:
                gap = abs(ts(run.get("timestamp")) - at)
                if gap <= 3 and (best is None or gap < best[0]):
                    best = (gap, pl["id"], run["pipeline_run_id"])
        if not best:
            return None, None
        events = call({"type": "assist_pipeline/pipeline_debug/get", "pipeline_id": best[1],
                       "pipeline_run_id": best[2]}).get("events") or []
    kinds = {e.get("type") for e in events}
    times = {e.get("type"): e.get("timestamp") for e in events}
    secs = None
    if times.get("run-start") and times.get("run-end"):
        secs = round(ts(times["run-end"]) - ts(times["run-start"]), 2)
    return "stt-vad-start" in kinds and "stt-end" not in kinds, secs


# ── context ───────────────────────────────────────────────────
def _safe(fn, default):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 — learning never gets in the way of listening
        log.debug("wake_learn: %s", str(e)[:120])
        return default


def _pc_ring():
    """The PC microphone's last seconds (raw 16 kHz PCM), b'' when the engine is off or muted."""
    import voice_ws
    for s in voice_ws.sessions():
        if getattr(s, "device", "") == "pc" and getattr(s, "alive", False) and not getattr(s, "muted", False):
            return bytes(getattr(s, "recent", b""))
    return b""


def _states():
    import ha_events
    return {s.get("entity_id"): s for s in ha_events.states() or []}


def sensitivity_entity(satellite):
    return "select." + re.sub(r"_assist_satellite?$", "", satellite.split(".", 1)[-1]) + "_wake_word_sensitivity"


def _context(satellite):
    """What can be read without asking anybody: playing media, the PC's own sound, the sensitivity."""
    import ambience
    import pc_audio
    amb = ambience.status()
    states = _states()
    sens = states.get(sensitivity_entity(satellite)) or {}
    return {"ambience": amb.get("kind") or "", "players": list(amb.get("players") or [])[:4],
            "pc_audio": bool(_safe(pc_audio.playing, False)),
            "sensitivity": sens.get("state") or "", "sensitivity_since": sens.get("last_changed") or ""}


def _room(satellite):
    """The satellite's room in lower case: its area in Home Assistant, else what its name says."""
    import listen_duck
    return _safe(lambda: listen_duck._area(satellite), "") or next(
        (w for w in ("living room", "bedroom", "kitchen", "bathroom", "hallway", "office")
         if w in satellite.lower().replace("_", " ")), "")


# ── recording ─────────────────────────────────────────────────
def _short(satellite):
    return re.sub(r"_assist_satellite?$", "", satellite.split(".", 1)[-1])[:40]


def _wav(path, pcm):
    import voice_dsp
    path.write_bytes(voice_dsp.wav_bytes(pcm, RATE))
    return path.name


def record(p, kind, confirmed, now=None):
    """Writes the log line and the clips; -> the entry."""
    now = time.time() if now is None else now
    room = _room(p["satellite"])
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(p["at"]))
    clips = list((p.get("entry") or {}).get("clips") or [])     # "marked" after a suspected one: same audio
    if kind in ("again", "silent", "marked", "voice") and not clips:
        try:
            CLIPS.mkdir(parents=True, exist_ok=True)
            base = f"{stamp}-{_short(p['satellite'])}-{kind}"
            if len(p["pcm"]) >= RATE:                       # half a second and more
                clips.append(_wav(CLIPS / f"{base}-after.wav", p["pcm"]))
            near_pc = any(w in f"{p['satellite'].lower()} {room}".replace("_", " ") for w in PC_ROOMS)
            if kind in ("again", "marked") and near_pc and len(p["ring"]) >= RATE:
                clips.append(_wav(CLIPS / f"{base}-trigger.wav", p["ring"]))
            _prune()
        except OSError as e:
            log.warning("false wake-up: clip not saved (%s)", str(e)[:120])
    ctx = p.get("context") or {}
    entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p["at"])), "ts": round(p["at"], 1),
             "wake": f"{p['at']:.6f}",     # the same wake-up logged twice (suspected, then "false alarm") counts once
             "kind": kind, "confirmed": bool(confirmed), "satellite": p["satellite"], "room": room,
             "after_s": round((p["heard_at"] or now) - p["at"], 1), "clips": clips,
             "sensitivity": ctx.get("sensitivity", ""), "sensitivity_since": ctx.get("sensitivity_since", ""),
             "ambience": ctx.get("ambience", ""), "players": ctx.get("players", []), "pc_audio": ctx.get("pc_audio", False)}
    with _LOCK:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    log.info("false wake-up %s (%s) at %s%s", "confirmed" if confirmed else "suspected", KIND_TEXT.get(kind, kind),
             _short(p["satellite"]), f", playing: {entry['ambience'] or 'PC sound'}" if entry["ambience"] or entry["pc_audio"] else "")
    if confirmed:
        _safe(lambda: propose(p["satellite"], now), None)
    return entry


def _prune():
    files = sorted(CLIPS.glob("*.wav"), key=lambda f: f.name)
    for f in files[:max(0, len(files) - KEEP)]:
        try:
            f.unlink()
        except OSError:
            pass


def entries(days=DAYS, now=None):
    """One entry per wake-up: a suspected one confirmed later by "false alarm" counts once, as confirmed."""
    now = time.time() if now is None else now
    out = {}
    try:
        for line in LOG.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("kind") == "stop":
                continue                 # until 2026-11-27 a bare "stop" counted; often it was a change of mind
            if now - float(e.get("ts") or 0) <= days * 86400:
                key = (e.get("satellite"), e.get("wake") or id(e))
                if key not in out or e.get("confirmed") or not out[key].get("confirmed"):
                    out[key] = e
    except OSError:
        pass
    return list(out.values())


# ── learning: the sensitivity ─────────────────────────────────
def _changed_ts(iso):
    """HA's last_changed ("2026-11-20T12:29:43.123+00:00") -> epoch seconds, 0 when unreadable."""
    import datetime
    try:
        return datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def propose(satellite, now=None):
    """Enough confirmed false wake-ups since the sensitivity was last touched -> a proposal, one step down."""
    now = time.time() if now is None else now
    if not PROPOSE_N:
        return None
    entity = sensitivity_entity(satellite)
    state = _states().get(entity) or {}
    level = state.get("state") or ""
    if level not in LEVELS or level == LEVELS[-1]:
        return None                       # unknown, or already the least sensitive: only a new model helps
    since = _changed_ts(state.get("last_changed"))
    mine = [e for e in entries(DAYS, now) if e.get("satellite") == satellite and e.get("confirmed")
            and float(e.get("ts") or 0) > since]
    if len(mine) < PROPOSE_N:
        return None
    import proposals
    source = f"wake_learn:{satellite}"
    for old in proposals._load():
        if old.get("source") == source and old.get("status") in ("open", "declined") \
                and now - float(old.get("created") or 0) < DAYS * 86400:
            return None                   # already asked this week
    lower = LEVELS[LEVELS.index(level) + 1]
    room = _room(satellite).capitalize() or _short(satellite)
    playing = sorted({e.get("ambience") or ("PC sound" if e.get("pc_audio") else "") for e in mine} - {""})
    why = (f"{len(mine)} false wake-ups in 7 days, each one cancelled with a second “Jarvis” or reported as a “false alarm”"
           + (f"; playing at the time: {', '.join(playing)}" if playing else "")
           + f". One step less sensitive ({LEVEL_TEXT[lower]}) wakes up by mistake less often, but is more likely to miss “Jarvis” from a distance.")
    return proposals.add("wake_sensitivity", f"Satellite {room}: make the wake word less sensitive", why,
                         {"entity": entity, "option": lower, "from": level, "satellite": satellite, "room": room}, source)


def apply(payload):
    """An accepted proposal: sets the satellite's sensitivity select in Home Assistant, nothing else."""
    entity, option = str(payload.get("entity") or ""), str(payload.get("option") or "")
    if not SENSITIVITY.match(entity) or option not in LEVELS:
        return "That is not a satellite's sensitivity setting."
    import jarvis_mcp
    try:
        jarvis_mcp._ha("/api/services/select/select_option", {"entity_id": entity, "option": option})
    except Exception as e:  # noqa: BLE001
        return f"Home Assistant did not accept the setting ({str(e)[:80]})."
    return f"The wake word in the {payload.get('room') or 'room'} is now set to {LEVEL_TEXT[option]}."


# ── telling ───────────────────────────────────────────────────
ASK = re.compile(r"false (?:wake|trigger|activation|alarm)|"
                 r"(?:woken?|wake|triggered|activated|set off|went off|gone off)(?: up)? "
                 r"(?:by mistake|by accident|falsely|wrongly|for no reason|without reason)|"
                 r"(?:falsely|wrongly|accidentally|mistakenly) (?:woken?|triggered|activated|set off)")


def summary_text(days=DAYS, now=None):
    es = entries(days, now)
    sure = [e for e in es if e.get("confirmed")]
    unsure = [e for e in es if not e.get("confirmed")]
    if not es:
        return f"In the last {days} days I have not noticed any false wake-up, Sir."
    rooms = {}
    for e in sure:
        r = (e.get("room") or "").capitalize() or _short(e.get("satellite") or "?")
        rooms[r] = rooms.get(r, 0) + 1
    parts = [f"In the last {days} days {len(sure)} confirmed false wake-up{'s' if len(sure) != 1 else ''}"
             + (" (" + ", ".join(f"{r} {n}" for r, n in sorted(rooms.items())) + ")" if rooms else "")
             + f" and {len(unsure)} suspected."]
    playing = [e.get("ambience") or ("PC sound" if e.get("pc_audio") else "") for e in sure]
    loud = sum(1 for x in playing if x)
    if sure and loud:
        parts.append(f"During {loud} of them the TV, music or sound on the PC was playing.")
    clips = sum(len(e.get("clips") or []) for e in es)
    if clips:
        parts.append(f"{clips} recordings are ready as counter-examples for the next training.")
    return " ".join(parts)


# "Jarvis, false alarm" — short, easy to say right after a wrong wake-up; the longer ways work as well
MARK = re.compile(r"\bfalse (?:alarm|wake|trigger|activation)"
                  r"|(?:woken?|woke|triggered|activated|set off|went off|gone off|started)(?: \w+){0,2} "
                  r"(?:by mistake|by accident|falsely|wrongly|for no reason|without (?:a )?reason)"
                  r"|(?:falsely|wrongly|accidentally|mistakenly) (?:woken?|triggered|activated|set off|went off)")
QUESTION = re.compile(r"\b(?:how (?:often|many)|when|which|were there|did you have|what (?:is|are|does|was)|"
                      r"count|statistics?|overview|show|tell me|list)\b")


def _mark_words(n):
    """A statement about the last wake-up, not a question about them; "false alarm" only in a short sentence
    (the smoke detector's false alarm is something else)."""
    if not n or QUESTION.search(n) or not MARK.search(n):
        return False
    return "false alarm" not in n or len(n.split()) <= 6 or bool(re.search(r"\b(?:that was|the last|just now)\b", n))


def is_mark(text):
    import router
    return _mark_words(router._norm(text))


def _ago(seconds):
    s = int(round(seconds))
    if s < 90:
        return f"{s} seconds"
    m = round(s / 60)
    return "a minute" if m == 1 else f"{m} minutes"


def mark(now=None):
    """'False alarm': the newest finished wake-up within MARK_S was a false one -> confirmed, with its audio."""
    if not ENABLED:
        return "Learning from false wake-ups is switched off, Sir."
    now = time.time() if now is None else now
    with _LOCK:
        live = [p for p in _LAST if now - p["at"] <= MARK_S]
    if not live:
        return f"I cannot find a satellite wake-up in the last {_ago(MARK_S)}, Sir."
    p = live[-1]
    room = _room(p["satellite"]) or _short(p["satellite"])
    if p.get("marked") or (p.get("entry") or {}).get("confirmed"):
        return f"I have already noted the wake-up in the {room} as a false one, Sir."
    p["marked"] = True
    record(p, "marked", True, now)
    return (f"Noted, Sir: the wake-up in the {room} {_ago(now - p['at'])} ago was a false one. "
            "The recording joins the counter-examples.")


def handle(n):
    """Router: 'Jarvis, false alarm' marks the last wake-up; 'How often were you woken up by mistake?' -> the week's count."""
    if _mark_words(n or ""):
        return mark()
    return summary_text() if ASK.search(n or "") else None


def reset():
    """For the tests."""
    with _LOCK:
        _PENDING.clear()
        _OPENED.clear()
        _LAST.clear()
