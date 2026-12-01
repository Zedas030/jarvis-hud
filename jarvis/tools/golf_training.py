"""
Golf training from the Trackman coach: "Jarvis, how was my training?" — answered locally, 0 tokens.

The user, 2026-11-27 ("Take the next idea from the list": "Golf: evaluate the Trackman data"). The coach lives on the
PC (smart-home/golf, a scheduled Claude task at 10 pm: Trackman sync, analysis, coach page). Nothing for Jarvis runs
on the PC any more, so the coach sends one file after its run (jarvis_export.js --send → logs/trackman.json):
the last training days with the coach's target check (same numbers as the page), its short verdict and its three
areas to work on. The user chose that over a second Trackman login on the server. No new data when the PC stays off.

  {"updated": "...Z", "coach_date": "YYYY-MM-DD", "verdict": "...", "work_on": ["...", "...", "..."],
   "days": [{"day", "label", "shots", "driver_carry", "rounds": [{"course", "gross", "to_par"}],
             "targets": [{"label", "area", "value", "goal", "ok"}]}]}          oldest day first

  handle(n)   "How was my (last) training?", "How did the golf training on Monday go?",
              "What should I practise in golf?", "What does the golf coach say?"
  sync_note() the same as the note Memories/Golf rounds/Trackman training.md (on demand, not in the system
              prompt; memory_search finds it, so Claude knows it for longer questions)

  JARVIS_TRACKMAN   path of the file (logs/trackman.json)
"""
import datetime as dt
import json
import os
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PATH = pathlib.Path(os.environ.get("JARVIS_TRACKMAN", ROOT / "logs" / "trackman.json"))
NOTE = "Golf rounds/Trackman training.md"          # under Memories/, an on-demand folder (memory.ON_DEMAND_DIRS)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")

_GOLF = r"(?:golf\w*|trackman|simulator|range|driving range|tee shots?)"
_OTHER_SPORT = re.compile(r"\b(fitness|gym|run\w*|jog\w*|strength|weights?|swim\w*|bike|biking|cycling|football|"
                          r"soccer|tennis)\b")
_TRAIN = (r"(?:golf ?(?:training|practi[cs]e|session|lesson)|training|training session|practi[cs]e session|"
          r"(?:my|the|last|coaching) lesson|trackman\w*|simulator\w*)")
_HOW = re.compile(r"\b(?:(?:how (?:was|were|went)|what came out of)\b.{0,40}\b" + _TRAIN
                  + r"\b|(?:how is|hows|tell me about|sum up|summari[sz]e|summary of) my\b.{0,25}\b" + _TRAIN
                  + r"\b|how (?:did|has) .{0,30}\b" + _TRAIN + r"\b.{0,20}\b(?:go|gone|going|turn out|look)\b)")
_PRACTICE = re.compile(r"\b(?:what should i .{0,40}(?:practi[cs]e|train|improve|work on|do)|my (?:weak spots|work areas)"
                       r"|what (?:does|did) (?:the|my) (?:golf ?)?coach (?:say|think)|whats (?:the|my) (?:golf ?)?coach saying)\b")
_MONTH = "(" + "|".join(m.lower() for m in MONTHS) + ")"
_DATE = re.compile(rf"\b{_MONTH} (\d{{1,2}})(?:st|nd|rd|th)?\b|\b(\d{{1,2}})(?:st|nd|rd|th)? (?:of )?{_MONTH}\b")


def load():
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("days") else None


def _label(day):
    d = dt.date.fromisoformat(day)
    return f"{WEEKDAYS[d.weekday()]}, {MONTHS[d.month - 1]} {d.day}"


def _sentences(text, limit):
    out = ""
    for s in re.split(r"(?<=[.!?])\s+", (text or "").strip()):
        if out and len(out) + len(s) > limit:
            break
        out = f"{out} {s}".strip()
    return out


def _pick(data, n):
    """The day asked about ("on Monday", "the day before yesterday"), else the newest."""
    days = data["days"]
    m = _DATE.search(n)                                        # "on October 29", "on the 29th of October"
    if m:
        month = [x.lower() for x in MONTHS].index(m.group(1) or m.group(4)) + 1
        hit = [d for d in days if d["day"][5:] == f"{month:02d}-{int(m.group(2) or m.group(3)):02d}"]
        return hit[-1] if hit else None
    if "lesson" in n:
        hit = [d for d in days if "lesson" in (d.get("label") or "").lower()]
        if hit:
            return hit[-1]
    try:
        import episodes
        when = episodes.period(n)
    except Exception:  # noqa: BLE001
        when = None
    if when:
        hit = [d for d in days if when[0].isoformat() <= d["day"] <= when[1].isoformat()]
        return hit[-1] if hit else None
    return days[-1]


def day_text(d, newest=True):
    what = d.get("label") or "training"
    head = (f"Your last training was on {_label(d['day'])}" if newest else f"On {_label(d['day'])}") \
        + f", {what}: {d.get('shots', 0)} shots"
    if d.get("driver_carry"):
        head += f", the driver carried {d['driver_carry']} metres on average"
    parts = [head + "."]
    rounds = d.get("rounds") or []
    if rounds:
        parts.append("On the course: " + ", ".join(f"{r['course']} in {r['gross']} shots" for r in rounds[:3]) + ".")
    targets = d.get("targets") or []
    ok = [t for t in targets if t.get("ok")]
    if targets:
        line = f"Targets reached: {len(ok)} of {len(targets)}"
        if ok:
            line += ", among them " + " and ".join(t["label"].replace(" Ø", "") for t in ok[:2])
        parts.append(line + ".")
    return " ".join(parts)


def handle(n):
    n = f" {n.strip()} "
    practice = _PRACTICE.search(n) and (re.search(r"\b" + _GOLF, n) or "coach" in n or "weak spot" in n
                                        or "work area" in n or re.search(r"\btraining\b", n))
    how = _HOW.search(n) and not _OTHER_SPORT.search(n)
    if not (practice or how):
        return None
    data = load()
    if not data:
        return ("I have no data from the golf coach yet, Sir. It sends them in the evening after its analysis, "
                "when the PC is running.")
    if practice and not how:
        b = data.get("work_on") or []
        text = ("The coach sees three areas to work on: " + "; ".join(x.rstrip(".") for x in b) + ".") if b else ""
        verdict = _sentences(data.get("verdict"), 240)
        if verdict:
            text += f" Its verdict: “{verdict}”"
        return (text.strip() or "The coach has not written a verdict yet, Sir.") + " The details are on the coach page."
    d = _pick(data, n)
    if not d:
        return "I have no Trackman training for that day, Sir."
    text = day_text(d, newest=d is data["days"][-1])
    if d is data["days"][-1] and data.get("coach_date") == d["day"]:
        verdict = _sentences(data.get("verdict"), 160)
        if verdict:
            text += f" The coach says: “{verdict}”"
    return text


def sync_note():
    """Writes the vault note when the file is newer than the note. Returns True when written."""
    import memory
    data = load()
    if not data:
        return False
    path = memory.MEMORY_DIR / NOTE
    try:
        if path.exists() and path.stat().st_mtime >= PATH.stat().st_mtime:
            return False
    except OSError:
        return False
    lines = ["---", "type: golf round", f"updated: {str(data.get('updated', ''))[:10]}",
             "source: Trackman coach on the PC (jarvis_export.js)", "---", "", "# Trackman training", "",
             "Sent by the golf coach on the PC, every evening after its analysis. Belongs to [[Golf]].", ""]
    if data.get("verdict"):
        lines += ["## The coach's verdict", "", data["verdict"], ""]
    if data.get("work_on"):
        lines += ["## Areas to work on", ""] + [f"- {b}" for b in data["work_on"]] + [""]
    lines += ["## Training days", ""]
    for d in reversed(data["days"]):
        lines.append(f"### {d['day']} · {d.get('label') or 'Training'} · {d.get('shots', 0)} shots")
        for r in d.get("rounds") or []:
            lines.append(f"- Round {r['course']}: {r['gross']} shots ({r['to_par']:+d})")
        for t in d.get("targets") or []:
            lines.append(f"- {'reached' if t.get('ok') else 'not reached'}: {t['label']} {t['value']} "
                         f"(target {t.get('goal', '?')})")
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    os.replace(tmp, path)
    return True


def start():
    import background
    background.loop("golf_training", 600, sync_note, pausable=False)
