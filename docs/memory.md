[← Back to the README](../README.md)

# Memory and learning

Resources, context and tasks, the learning modules and the lasting memory in the Obsidian vault.

## Resources, context, tasks and memory

Further build-out stages on the existing architecture. All of them run without an LLM unless noted, and each can be switched off on its own.

| Module | File | What it does | Commands |
|---|---|---|---|
| **Resource manager** | `resources.py` | Measures VRAM, RAM, Ollama, the GPU voice and Whisper with real values. Keeps a reserve free (`JARVIS_VRAM_RESERVE_MB`). When memory gets tight, it only gives memory back while idle: first unload Ollama, then pause the GPU voice (Piper speaks), then Whisper to the CPU. Later it brings everything back. It never interrupts a conversation. | *"How full is the graphics card?"* · HUD: the "GPU budget" line |
| **Skill factory** | `skill_factory.py` | Learned wordings are a **draft** at first. When Claude resolves the same wording to the same devices for the 2nd time, it applies by itself from then on, after the check (device present and switchable, no collision with routines; since 2026-11-23 without a card, `JARVIS_SKILL_AUTO=0` brings the card back). If the check fails, a card comes. *"Bedroom light in the bedroom"* and *"bedroom light"* count as the same wording. Every version is stored and can be taken back. | *"What have you learned?"*, *"Take back the reading lamp rule"* |
| **Own words** | `learning.py` → `words` | Your words for what Jarvis knows: *"tunes"* means music (built in), *"noodling means music"*, *"When I say noodling I mean music"*, *"By bedside light I mean the reading lamp"*. If you say it yourself, it applies at once; if Claude notices a paraphrase (`learn_word`), it applies from the 2nd time. The router reads every request with the words replaced, Claude gets it as you said it. Words like "not", "on", "off" are never learned. | *"Forget noodling"*, *"What have you learned?"* |
| **Context engine** | `context.py` | Queries time, calendar, weather, timers, due plans, warnings, PC and house in parallel, with a time limit and a cache. Stale or missing sources are marked. Every LLM request gets a short "situation". | *"What does my day look like?"* (local) |
| **Task engine** | `tasks.py` | Checks in steps (NAS, Pi, network, PC, smart home, everything). Every step has a time limit, retries and its own result check; cancelling is possible at any time. At the end there is a report with a recovery plan. Nothing is **ever** repaired automatically. | *"Check my NAS"*, *"System check"*, *"Cancel the check"* |
| **Memory intelligence** | `memory_intel.py` | Duplicates are not stored. A contradiction (e.g. a different place of residence, a different date) is **never** overwritten; Jarvis asks. Names of people, projects and devices become links in the graph. A "guessed" source and an expiry date per entry are possible. | *"Check my memory"* |
| **Monitoring** | `monitoring.py` | Storage forecast for the NAS, system disk and Pi card with the data basis and a confidence. Recurring outages are named. The same notices from several sources are merged, at most 6 spoken notices per hour. | *"When will the NAS be full?"* |
| **Document search** | `docsearch.py` | A local full-text index (SQLite FTS5) over the shared folders and `JARVIS_DOC_ROOTS`, with the place found and its position (for a PDF the page). | *"What does the manual say about the lint filter?"* |
| **Vision** | `vision.py` | Describes the screen with Claude when local text recognition is not enough (layout, where a button is). Only on request, with a **card per picture**. Blocked for password, bank and chat windows. The picture goes to Claude without tools and is deleted afterwards. Without Claude, vision stays off. | *"Where do I find the setting in this window?"* |

| Variable | Default | Purpose |
|---|---|---|
| `JARVIS_RESOURCES`, `JARVIS_VRAM_RESERVE_MB`, `JARVIS_VRAM_HYSTERESIS_MB` | `1`, `1500`, `1000` | Resource manager, free reserve, margin for bringing things back |
| `JARVIS_TTS_VRAM_MB`, `JARVIS_WHISPER_VRAM_MB` | `4000`, `1800` | Needs of the GPU voice and of Whisper (a setting, not a measurement) |
| `JARVIS_OLLAMA_IDLE_S`, `JARVIS_OLLAMA_SMALL_MODEL` | `180`, empty | Unload Ollama after idling; a smaller model when memory is tight |
| `JARVIS_SKILL_MIN_SEEN` | `2` | From this many repetitions a draft is suggested |
| `JARVIS_CONTEXT_TIMEOUT` | `4` | Time limit per context source in seconds |
| `JARVIS_TASK_STEP_TIMEOUT`, `JARVIS_TASK_MAX_RUNNING` | `45`, `2` | Time limit per check step, simultaneous checks |
| `JARVIS_FORECAST_WINDOW`, `JARVIS_FORECAST_WARN_DAYS` | `30`, `60` | Forecast window, warning threshold in days |
| `JARVIS_DEDUP_SECONDS`, `JARVIS_SAY_PER_HOUR` | `1800`, `6` | Merge identical notices, spoken notices per hour |
| `JARVIS_HOME_IGNORE` | inverters, internet access switches | Entities the smart home check skips (regex) |
| `JARVIS_DOCSEARCH`, `JARVIS_DOC_ROOTS`, `JARVIS_DOC_MAX_FILES`, `JARVIS_DOC_MAX_MB` | `1`, empty, `5000`, `20` | Document search, more folders, limits |
| `JARVIS_VISION`, `JARVIS_VISION_MODEL`, `JARVIS_VISION_MAX_WIDTH` | `1`, `sonnet`, `1600` | Image description on/off, model, maximum picture width |

Local data (in `.gitignore`): `logs/tasks.json`, `logs/metrics_daily.json`, `logs/docindex.sqlite`, `config/learned.history.jsonl`.

## Learning modules

Four modules run in the background, each in its own file. For all of them:
- **No work topics:** whatever looks like work is neither logged nor evaluated nor stored (`privacy.py`, own terms in `JARVIS_WORK_TERMS`). That also applies to the conversation log and to `memory_save`.
- **Changes only with a card:** background jobs change nothing themselves. They file a suggestion (`proposals.py`), Jarvis mentions it in the next conversation, explains what happens and why, and only the confirmation card (`proposal_accept`) carries it out. The explanation is on the card as well.
- **First the calendar, then the suggestion:** before Jarvis suggests an appointment for entering or enters one himself (`calendar_add`, appointments from mails, deliveries), the code reads the calendar for that day (`icloud_calendar.check`). If there already is an appointment with a similar title, no suggestion and no card come; if it overlaps with another one, that is on the card and in the announcement.

| Module | File | What it does | When |
|---|---|---|---|
| **Learning loop** | `reflection.py` | After every conversation rates what went well and what was corrected, and writes that into the note **Learning log**. Condenses the week into rules; confirmed rules are in **Preferences** under "Learned rules" and apply in every conversation from then on. *"Drop the rule …"* removes one again. | 30 min after the last exchange; rules on Sundays from 19 h |
| **Weekly review** | `weekly_review.py` | Fetches sleep, steps, stress, Body Battery and golf rounds from Garmin every day, on Sundays a review with a comparison to the week before and patterns (calculated in code, with the number of days). Meal times, alcohol and coffee Jarvis notes down when you say them (*"I ate at 10 pm"*). Note: **Health/Weekly review YYYY-Wnn** | fetch from 9 h; review on Sundays from 18 h |
| **Health over months** (since 2026-11-22) | `health_history.py` | Every Garmin day stays in `logs/health_daily.json` for good (since 2026-11-22 also heart rate variability HRV and intensity minutes), mirrored daily to `vault/Data/health_daily.json` so that it goes to the NAS with the vault. For every finished month a note that never expires: monthly average, comparison with the month before and the same month last year, patterns over all data so far (at least 8 days with and 8 without, with the count), plus all daily values as a table. Tool `health_history` for questions like *"How has my sleep developed since the summer?"* or *"What stands out in my values?"*: monthly values, the trend of the last 30 days against the 90 before, patterns. Only accumulations, no diagnosis. Note: **Health/Monthly review YYYY-MM** | daily after the fetch; the note from the 1st for the month before |
| **Homelab watcher** | `homelab_watch.py` | Home Assistant, Pi (services, containers, temperature, memory card, load), NAS and important devices from `config/homelab.json`. Reports outages only after two checks, once per incident plus the all-clear, at night only critical ones, conspicuous values against fixed limits and, after a learning week, also against its own normal values. New WiFi devices are still reported by the existing watcher. 0 tokens. | every 5 minutes |
| **Suggestions** | `suggestions.py` | Suggests a new ability that fits the habits of the last two weeks, with a reason. Routines and reminders it sets up itself after the card; what would need new code is only noted. A list with status in the note **Suggestions**. | Tuesdays and Fridays 18:30 |

Background jobs use Claude Haiku (`JARVIS_BACKGROUND_MODEL`) as their own short call, without tools and without blocking the conversation; if Claude is at its limit, only Groq or Ollama (never Gemini). Usage is in `logs/usage.jsonl` as `background:…`, estimated at 30–60k tokens per week.

| Variable | Default | Purpose |
|---|---|---|
| `JARVIS_WORK_TERMS` | empty | Own work terms (company, colleagues, customers, projects), comma-separated |
| `JARVIS_REFLECT`, `JARVIS_REVIEW`, `JARVIS_HOMELAB`, `JARVIS_SUGGEST` | `1` | Module on/off |
| `JARVIS_REFLECT_IDLE_MIN`, `JARVIS_REFLECT_WEEK_HOUR`, `JARVIS_MAX_RULES` | `30`, `19`, `20` | Learning loop |
| `JARVIS_HEALTH_MONTHLY`, `JARVIS_HEALTH_BACKFILL` | `1`, `30` | Monthly reviews on/off; how many days Jarvis fetches afterwards when he was off for a while |
| `JARVIS_REVIEW_HOUR`, `JARVIS_LATE_MEAL`, `JARVIS_PATTERN_DAYS` | `18`, `21:00`, `42` | Weekly review |
| `JARVIS_HOMELAB_SECONDS`, `JARVIS_HOMELAB_CONFIRM`, `JARVIS_HOMELAB_MAX_PER_DAY` | `300`, `2`, `2` | Watcher; devices and limits in `config/homelab.json` (template `config/homelab.example.json`) |
| `JARVIS_SUGGEST_DAYS`, `JARVIS_SUGGEST_TIME` | `1,4`, `18:30` | Suggestions (Monday = 0) |
| `JARVIS_BACKGROUND_MODEL`, `JARVIS_PROPOSAL_DAYS` | `haiku`, `7` | Model of the background jobs, expiry of open suggestions |

Local data (all in `.gitignore`): `logs/health_daily.json`, `logs/proposals.json`, `logs/homelab_baseline.json`, `config/homelab.json`.

## Memory

```
vault/
├─ Memories/         Profile · Commands · Preferences · Websites · Knowledge · Network · Smart Home
│  ├─ People/        one note per person
│  ├─ Projects/      one note per project
│  └─ Network devices/   created automatically by the network watcher
├─ Conversations/    daily logs (automatic)
└─ Trash/            expired notes, deleted after 30 days
```

- **Obsidian compatible:** front matter with `type`, `importance` and optionally `expires`, links through `[[wikilinks]]`. The 3D graph in the HUD is built from that.
- **Targeted retrieval instead of the whole context:** the prompt only holds the profile and the commands. Everything else Jarvis fetches through `memory_search` (full text, weighted) and `memory_read`.
- **Remembering on his own** through `memory_save`, without you having to say "remember".
- **Saving after the conversation (since 2026-11-10):** 30 minutes after the last exchange the learning loop (`reflection.py`) picks, in the same call, up to three lasting facts **you yourself** said (people, preferences, appointments, hobbies) and saves them without a card through the same path as `memory_save`: duplicates are skipped, a contradiction is never overwritten, work topics stay out, source "inferred" with the date. Allowed notes: Profile, Preferences, Appointments, Knowledge, Golf, Health, People/…, Projects/… (never Commands, Websites or Smart Home). TV sound (sentences in another language) does not count as conversation. Every entry is listed in the **Learning log** as "Saved" or "Not saved"; *"Forget that …"* takes it out again. Switch off: `JARVIS_REMEMBER=0`.
- **Search index (since 2026-11-10):** `memory_index.py` keeps a SQLite FTS5 index (`logs/memory_index.sqlite`) over all notes and **every single exchange** with its date. `memory_search` asks the index first (bm25, facts before conversations, newer conversations before older ones, accents and word beginnings match). Exchanges stay in the index even when the daily log is deleted after 30 + 30 days; so *"What did I once tell you about …?"* finds things months old.
- **Search by meaning (since 2026-11-26):** next to the word index `memory_vec.py` keeps a vector for every note (in sections of about 700 characters) and every exchange (`logs/memory_vec.sqlite`). The model `embeddinggemma` (622 MB, Google) runs locally in Ollama on the server, nothing leaves the house. Since then `memory_search` merges the word hits and the meaning hits on equal terms (reciprocal rank fusion), and Claude picks from them. So *"How did my last golf training go?"* finds the note Golf and a scorecard instead of "last update", and the word search still finds names like "Fritzbox". A search takes about 0.1 s. New text is added every 10 minutes (about 0.1 s of computing per section; the first build with 1452 sections took 2 minutes). A different model (`JARVIS_EMBED_MODEL`) embeds everything anew by itself. Without Ollama Jarvis searches by words only, as before. Deliberately not automatic in every answer: repeated commands fit their old copies best ("What will the weather be like tomorrow?" 0.58 to last week's forecast), real topics lie lower (0.38–0.46). Showing hits automatically would mostly repeat old answers. Comparing both searches: `.venv/bin/python scripts/memory_vec_probe.py "question" …`. Off: `JARVIS_MEMORY_VEC=0`.
- **Day digest (since 2026-11-27):** from 4 in the morning `day_digest.py` sums up the conversations of every finished day in 2 to 6 points, plus at most 3 things that stayed open. The result is a note of its own, `vault/Day digests/Day <date>.md`. It is based on the exchanges in the index, so it also covers days whose log has already been deleted. Short commands like "light on" are only counted; work topics and links do not get in. The notes stay for good. `memory_search` finds them by word and by meaning, and *"What did we talk about yesterday?"* now reads out the topics instead of the first words of every exchange. It is a summary, not a fact somebody said, so it does not go into `Memories/` or the system prompt. Model: Claude Haiku through `background.ask`, as for learning from conversations, so one call per night. Measured on 2026-11-27: the local qwen2.5:7b took a minute per day on the server's CPU, missed the real topics and copied the example from the instruction. Haiku took 10 to 17 s and hit the topics. `JARVIS_DIGEST_LOCAL=1` sums up locally only anyway; then a point stays only if its words are in the log. If a day's exchanges change, it is summed up again. Dry run: `.venv/bin/python scripts/day_digest_probe.py --pending 2026-11-26`. Off: `JARVIS_DAY_DIGEST=0`.
- **Store on the NAS (since 2026-11-10):** once a day `memory_nas.py` puts the whole vault as `vault-YYYY-MM-DD.zip` and the index on the NAS (`JARVIS_MEMORY_NAS_DIR`, default `/home/Jarvis-Memory`, through the File Station API with `SYNOLOGY_URL`/`SYNOLOGY_USER`/`SYNOLOGY_PASSWORD`); 90 daily copies are kept. The working copy stays on the PC: SQLite over a network share breaks, and Jarvis should remember even when the NAS sleeps. If the NAS cannot be reached, he tries again every hour.
- **Weekly review of what he saved:** Sundays from 18:30 Jarvis lists what he saved by himself during the week (`memory_weekly.py`, only when there is something). For two days *"fine"* or *"strike number 2"* or *"strike the thing about Anna"* is enough; the entry moves to the trash. *"What did you remember this week?"* works any day. Only what he saved himself can be struck this way; everything else stays with *"Forget …"* and its card.
- **Check of the NAS store:** on Wednesdays Jarvis downloads the newest zip and the index again and opens both (zip test, SQLite integrity check, memories present, index not empty). If that fails or the last backup is older than 48 hours (`JARVIS_MEMORY_NAS_STALE_H`), the homelab watcher reports it like an outage, once plus the all-clear.
- **Restoring:** copy `memory_index.sqlite` from the NAS to `logs/` and unpack the newest `vault-….zip` into `vault/`, then restart Jarvis.
- **Forgetting systematically:** expiry dates, then the trash folder, then deletion.
- **Vault from the German edition:** the folder and note names are English here (`Memories`, `Conversations`, `Trash`, `Knowledge`, …). A vault from the German edition uses the German names (`Erinnerungen`, `Gespraeche`, `Papierkorb`, `Wissen`, …); rename the folders and notes before pointing this edition at it.
