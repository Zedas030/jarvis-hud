"""
The rest of the playlist behind a song the HA automation "Jarvis: music follows me" moved onto the bedroom Sonos.

Spotify Connect never lists the Sonos Era 100, so HA plays only the running track there, by its Spotify link (HA
knows no playlist). Just before, HA fires the event `jarvis_music_sonos` {player, track}. Jarvis reads Spotify's
queue at once — the old device still holds the session — waits until the Sonos plays that very track and adds the
queue behind it (media_player.play_media, enqueue add). Without Jarvis the bedroom stops after the one song.

Chosen by the user on 2026-11-19: an exception to "background jobs only propose" (CLAUDE.md, SECURITY.md). It only
fills the queue of a speaker HA just started on his own walk; it never starts, stops or turns up anything.
Widened by the user on 2026-11-27 for the way back (on_back): the song HA brought back is loaded again inside its list.

  on_event(data)              called by ha_events.py for every `jarvis_music_sonos`
  append(player, track)       the work, in the calling thread; returns a short result for the log
  on_back(data) / back(track) `jarvis_music_living_room` {track}: HA brought the music back onto the living-room
                              soundbar as that one track; Jarvis plays the same song at the same second inside the
                              playlist it remembered on the way out, so the list goes on (2026-11-27, the user:
                              "It should play the complete playlist then"). Only when Spotify plays exactly that
                              track without a list; nothing is started, stopped or turned up.

  JARVIS_SONOS_QUEUE          1 (default) / 0 = off
  JARVIS_SONOS_QUEUE_MAX      20 — Spotify's queue endpoint hands out about that many
  JARVIS_SONOS_QUEUE_WAIT_S   20 — how long the Sonos may take to start the track
"""
import os
import re
import threading
import time

import jarvis_log

log = jarvis_log.get(__name__)

ENABLED = os.environ.get("JARVIS_SONOS_QUEUE", "1").strip().lower() not in ("0", "false", "no", "off")
MAX = int(os.environ.get("JARVIS_SONOS_QUEUE_MAX", "20") or 20)
WAIT_S = float(os.environ.get("JARVIS_SONOS_QUEUE_WAIT_S", "20") or 20)
POLL_S = 1.0
_TRACK = re.compile(r"^spotify:track:[A-Za-z0-9]{22}$")
_CONTEXT = ("spotify:playlist:", "spotify:album:", "spotify:artist:")
_RECENT = {}             # (player, track) -> time: HA restarts its run on sensor flicker, the event can come twice
_LOCK = threading.Lock()
# what played before the walk into the bedroom: {"context", "tracks" (the moved song + what went behind it), "at"}
_MOVED = {}
MOVED_KEEP_S = 6 * 3600


def _ha(path, body=None):
    import jarvis_mcp
    return jarvis_mcp._ha(path, body)


def _logbook(message):
    try:
        _ha("/api/services/logbook/log", {"name": "Jarvis music", "entity_id": "input_select.user_room",
                                          "message": message})
    except Exception:  # noqa: BLE001 — the Jarvis log has it as well
        pass


def _plays(player, track):
    s = _ha(f"/api/states/{player}") or {}
    return s.get("state") == "playing" and track.split(":")[-1] in str((s.get("attributes") or {}).get("media_content_id") or "")


def _remember(track, tracks):
    """The playlist the old device still plays, for the way back (back()). Before 2026-11-27 the living room got
    the song alone and Spotify stopped after it."""
    import spotify
    try:
        state = spotify.playback() or {}
    except Exception:  # noqa: BLE001 — Spotify unreachable: nothing to remember
        state = {}
    with _LOCK:
        _MOVED.clear()
        if str(state.get("context") or "").startswith("spotify:"):
            _MOVED.update(context=state["context"], tracks={track, *tracks}, at=time.time())


def append(player, track):
    import spotify
    tracks = spotify.upcoming(MAX)
    _remember(track, tracks)
    if not tracks:
        ctx = spotify.now_playing()[0]
        tracks = [ctx] if ctx.startswith(_CONTEXT) else []
    if not tracks:
        return "nothing to add (Spotify knows no queue)"
    end = time.time() + WAIT_S
    while True:
        try:
            if _plays(player, track):
                break
        except Exception:  # noqa: BLE001 — HA restarting: try again until the time is up
            pass
        if time.time() >= end:
            return "the Sonos did not start the track, nothing added"
        time.sleep(POLL_S)
    added = 0
    for uri in tracks:
        kind = "playlist" if uri.startswith(_CONTEXT) else "music"
        try:
            _ha("/api/services/media_player/play_media",
                {"entity_id": player, "media_content_type": kind, "media_content_id": uri, "enqueue": "add"})
            added += 1
        except Exception as e:  # noqa: BLE001 — one track Sonos does not take must not cost the rest
            log.warning("Sonos queue %s: %s", uri, str(e)[:120])
    if not added:
        return "the Sonos took nothing"
    what = "the playlist" if tracks[0].startswith(_CONTEXT) else f"{added} tracks from the Spotify queue"
    _logbook(f"Jarvis adds {what} behind the song (the Sonos plays on afterwards).")
    return f"{added} added"


def on_event(data):
    if not ENABLED:
        return False
    player = str((data or {}).get("player") or "")
    track = str((data or {}).get("track") or "")
    if not (player.startswith("media_player.") and _TRACK.match(track)):
        return False
    now = time.time()
    with _LOCK:
        for k, t in list(_RECENT.items()):
            if now - t > 120:
                _RECENT.pop(k, None)
        if (player, track) in _RECENT:
            return False
        _RECENT[(player, track)] = now

    def run():
        try:
            log.info("Music moves to the bedroom: %s", append(player, track))
        except Exception as e:  # noqa: BLE001 — never let it break the live view
            log.warning("Sonos queue: %s", str(e)[:160])

    threading.Thread(target=run, daemon=True, name="sonos-queue").start()
    return True


def back(track):
    """HA just started `track` alone on the living-room soundbar (the way back from the Sonos). Same song, same
    second, inside the remembered playlist. Returns a short result for the log."""
    import spotify
    with _LOCK:
        moved = dict(_MOVED)
    ctx = moved.get("context") or ""
    if not ctx or time.time() - moved.get("at", 0) > MOVED_KEEP_S:
        return "no playlist remembered, the track stays alone"
    if track not in moved.get("tracks", ()):
        return "a different track from the one that moved, nothing changed"   # he started something else meanwhile
    end = time.time() + WAIT_S
    while True:
        try:
            state = spotify.playback()
        except Exception:  # noqa: BLE001
            state = None
        if state and state.get("playing") and state.get("track") == track:
            break
        if time.time() >= end:
            return "Spotify does not play the track, nothing changed"
        time.sleep(POLL_S)
    if state.get("context"):
        return "the playlist is already playing"                # the alarm playlist, or Spotify kept the list itself
    if not spotify.play_in_context(ctx, track, state.get("position_ms", 0), state.get("device_id")):
        return "Spotify did not accept the playlist, the track stays alone"
    with _LOCK:
        _MOVED.clear()
    _logbook("Jarvis continues the playlist in the living room (same track, same position).")
    return "playlist attached again"


def on_back(data):
    if not ENABLED:
        return False
    track = str((data or {}).get("track") or "")
    if not _TRACK.match(track):
        return False
    now = time.time()
    with _LOCK:
        if now - _RECENT.get(("back", track), 0) < 120:
            return False                                  # HA restarted its run on sensor flicker
        _RECENT[("back", track)] = now

    def run():
        try:
            log.info("Music back in the living room: %s", back(track))
        except Exception as e:  # noqa: BLE001 — never let it break the live view
            log.warning("Playlist in the living room: %s", str(e)[:160])

    threading.Thread(target=run, daemon=True, name="sonos-back").start()
    return True
