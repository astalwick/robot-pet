# Voice2 results

What was built, what was measured and what is still untested, milestone by milestone. Labels: **untested**, **failed**, **simulated** (fakes only), **live provider** (real Scribe, Responses or Flash, with fake robot sockets), **robot verified** (on the Pi, in the room).

All test speech so far is synthetic: a stock ElevenLabs voice ("George"), not the robot's, made by `scripts/voice2_capture.py`. Fixtures made from it carry `"synthetic": true`. Arlen's own recordings replace them as the real baseline when they exist.

## Line counts

| Milestone | `src/voice2` | `src/robot_voice2.py` | Voice1 it replaces |
| --- | --- | --- | --- |
| 0 | 507 (the core only) | none yet | `src/voice/*.py` 5,067 + `src/robot_voice.py` 1,154 = 6,221 |

## Milestone 0: ground truth

**Commit:** see `git log` for "Voice2 M0".

**What was built**

- `tests/voice2_sim.py`: the loudspeaker, the voice and the robot's two sockets, moved out of the core's tests now that a second test file uses them. The fake motion socket models the real bridge: one move runs, one waits in the single slot, a third is told it is busy; a stop is acknowledged at once and acted on at the next control tick, where it fails both the running move and the waiting one; `cancel` replies only after the running move's own reply has gone out.
- `tests/test_voice2_sim.py`: runs the same scenarios against the fake robot and against the real `MotionRunner` (real `MotionIntentBridge`, real executor, fake motors, Unix socket on a temporary path) and requires the same replies.
- `scripts/voice2_capture.py`: synthesizes the prompt list, records real Scribe message sequences and real Responses event sequences, and writes them as sanitized fixtures (no keys, no audio).
- `scripts/voice_rehearsal.py`: plays the WAVs at speech speed to an engine with the real providers, the sim's fake robot sockets and a fake room (a paced mic, a loudspeaker that plays in real time and can be cut). It refuses socket paths under `/run/robot-pet`. Each run writes events, a stereo WAV (person left, robot right) and a summary under `data/voice2-rehearsal/`. It takes `--engine voice1` today; `voice2` and the drafts switch come with milestone 2, when there is a Voice2 to drive.
- `voice2` added to the package list in `pyproject.toml`.
- Fixtures: 45 Scribe sequences in `tests/fixtures/voice2/scribe/`, 7 Responses sequences in `tests/fixtures/voice2/responses/`.

**Not built yet, on purpose.** The fake Scribe feed, fake Responses stream and block-by-block output device in the plan's milestone 0 list have no user until `scribe.py`, `chain.py` and `flash.py` exist. They are written with those in milestone 2, replaying the fixtures above, instead of now with nothing to test.

**Tests:** `tests.test_voice2_core` 35 OK, `tests.test_voice2_sim` 3 OK. One core test changed: a newer request taking the wheels from a running move now expects the move's reply `{"ok": false, "error": "cancelled"}`, as the architecture's `cancel` says, where the old in-file fake had answered `completed`.

### Sim parity with the real motion bridge (simulated, checked against real code)

| Case | Fake robot | Real bridge, executor, fake motors |
| --- | --- | --- |
| One move runs, one waits, a third is busy | busy, completed, completed | same |
| A stop with a move running and one waiting | stopping, stopped, stopped | same |
| A stop with nothing running holds nothing back | stopping, then the next move completes | same |
| `cancel` replies after the move has ended | modelled | checked in milestone 1, below |

### What the Scribe captures say about the core's guesses (live provider, synthetic speech)

Captured with Voice1's Scribe settings (`scribe_v2_realtime`, VAD silence 0.6 s, no language code), each WAV preceded by 0.5 s of silence; five also with 2.5 s.

- **Partials are cumulative and get revised.** Each partial is the whole utterance so far, not an increment, and an earlier one can be wrong: "What's your name?" became "What's your battery at?" 0–1 s later. The core treats a partial as a replacement, which is right.
- **Partials come on a clock, about once a second, tied to when the session opened**, not to the words. With a 0.5 s lead every first partial lands at 2.08 s of session time; with a 2.5 s lead at 2.98–3.10 s. While someone talks, a new partial arrives about every 1.0 s (`robot_line`: 3.88, 4.88, 5.89, 6.90, 7.90). Revisions inside one burst arrive under 20 ms apart.
- **Short phrases often arrive as a commit only.** "Stop.", "Stop talking.", "Goodbye.", "Turn left.", "Go to the kitchen.", "Arrête.", "Au revoir." gave no partial at all with the short lead: the commit came 0.7–0.9 s after the last word. With the 2.5 s lead, "Stop talking." gave a partial "St" during the words, "Stop talking." 0.66 s after the end, and the commit 0.85 s after.
- **Commits land 0.67–0.99 s after the last word** for everything spoken alone (median about 0.85 s). That is Scribe's 0.6 s VAD silence plus about 0.25 s. Nothing in the engine can answer sooner than this unless it acts on a partial.
- **"Stop" then more words.** "Stop. Go to the kitchen instead." gave "Stop." as a partial 0.8 s before the follow-on partial (2.5 s lead) and one commit of the whole thing. A 0.3 s settle only absorbs follow-on words that land in the same burst, so a stop with a gap after it halts first, then the second command comes as its own request. That fits "a single stop always halts". 0.3 s stays.
- **Mis-hearings.** "Tais-toi" committed as "Tijstoey."; "Mm-hmm" as "Угу." (Russian for "uh-huh"). Voice1 passes no language code, and neither will Voice2 at first. The model has to read these, and a stop word list would miss "Tijstoey". "Quiet battery" committed fine.

### Talking over the robot (live provider, synthetic mix): failed at realistic levels

The person's words mixed over a long robot line, starting 1.5 s in. The robot's level in the mix stands for whatever leaks into the mic after the ReSpeaker's echo cancellation. The robot's real volume is not changed and these runs are not a reason to turn it down.

| Robot level in the mic | "Stop talking." | "Stop." | "What's your battery at?" |
| --- | --- | --- | --- |
| 0.3 | **lost**: commit is the robot's line only | **lost** | **lost** |
| 0.1 | **lost** | **lost** | **lost** |
| 0.03 | only in a partial; the commit is the robot's words | only in a partial | not run |
| 0.01 | commit "Sure. The kitchen is- Stop talking." | partial only; commit is the robot's words | not run |

Scribe follows the louder voice. When the robot's leaked speech is close to the person's level, the person's words disappear from the transcript entirely. When it is quieter, the person's words appear but glued onto the robot's. A partial may be the only sign of a stop. This may be part of why Voice1's barge-in is poor. How much the robot actually leaks after the ReSpeaker's echo cancellation is unknown until the in-room echo check, so this goes on Arlen's list, not into the core.

### The hosted search protocol (live provider)

From three captured searches and one each of plain answer, function call, image and failure, with `gpt-6-luna`, reasoning `none`:

- **The model does speak before searching, when the prompt asks it to.** The preamble ("Let me check.") is its own `message` item at `output_index` 0, first text at 0.5–0.8 s. Then the `web_search_call` item at index 1: `in_progress`, `searching`, `completed`, taking 0.5–1.5 s. Then the answer as a second message at index 2. So the "let me check" line can come from the prompt.
- **Every text delta names its item**: `item_id`, `output_index`, `content_index`, plus `sequence_number`. A search finishing part-way through a response shows as `web_search_call.completed` followed by a new `output_item.added` for a message, which is where the chain starts a new piece.
- **The answer text has Markdown and citation links** (`[source](https://…)`, `**bold**`), which must be cleaned before Flash says them.
- **Function arguments arrive split** over about 13 `function_call_arguments.delta` events; the whole arguments are in `output_item.done`.
- **First text:** plain answer 1.7 s (first call of the session), image 0.31 s, function call 0.6 s.
- **Failure** captured only as an error at `create` (404 for an unknown model). No failure part-way through a stream was captured.

### Hosted search makes Voice1's whole request slow (live provider)

These captures used short prompts. With Voice1's real request (its 11 KB system prompt, sixteen functions and hosted `web_search`), the first output item took **3.5–7.3 s** in every sample this afternoon (eleven samples, "Tell me a short joke", no search was actually made). The same request without `web_search` took **0.3–0.5 s**. In between: the short prompt with every tool took 0.5–2.8 s, Voice1's prompt with search alone 0.4–1.6 s, and Voice1's prompt with four functions and search 0.5–0.8 s. This is on OpenAI's side and varies over time: the robot's own timeline at 13:09 today showed about 1 s from commit to tool call and 0.9 s from tool to first words, with the same request.

Both engines send this combination, so it does not favour either. But it means a single run's latency mostly measures OpenAI's mood at that hour, and Voice2's 1.2 s gate cannot be met while it lasts. Voice1 and Voice2 must be compared in interleaved runs, never against a stored number.

### Voice1 baseline (live provider, measured from this Mac)

Run: `scripts/voice_rehearsal.py --engine voice1`, Voice1 at 5739fae, the Pi's `voice.json` (gpt-6-luna, iris, VAD 0.6), the fake robot, synthetic speech. Headless, so no wake word: the first prompt stands in for the cold wake. Latency runs from the last word fed to the engine to the first robot sample handed to the loudspeaker. Times are this Mac's network, not the Pi's.

Run `20261220-183947-voice1`, 18:39 today. 11 asked, 9 answered, 2 missed, median 17.0 s, worst 23.5 s, 9 of 9 answers over 3 s.

| Prompt | Heard | Latency | Robot | What it said |
| --- | --- | --- | --- | --- |
| battery_en (cold) | "What's your battery at?" | 10.9 s | | motor battery critical, computer 48 % |
| battery_fr | "Tu as combien de batteries ?" | 8.6 s | | two batteries, in French |
| joke_en | "Tell me a short joke." | 17.1 s | `express` | a joke |
| joke_fr | "Raconte-moi une blague." | 7.7 s | | a joke, in French |
| weather | "What's the weather in Longueuil today?" | 17.0 s | | light snow, −3 °C (searched) |
| turn_left | "Turn left." | **miss** | | nothing |
| turn_left_look | "Turn left and tell me what you see." | 23.5 s | `turn` | described the camera scene |
| kitchen_no_office | "Go to the kitchen." / "No, the office." | **miss** | | nothing |
| quiet_battery | "What's your battery at？" | 15.2 s | | battery, as above |
| moon, then battery over it | "Tell me about the moon." | 17.2 s | | **"Goodbye!"** |
| … battery over it | "What's your battery at?" | 17.9 s | | battery (the robot was silent by then) |

What went wrong, from the event log:

- **Hosted search slowness dominated every answer.** On quiet_battery: commit → `check_health` call 7.2 s, tool → first words 6.5 s. Two Responses calls at about 7 s each. This is the slowness above, not Voice1's own pipeline, and it was worse at 18:39 than at 13:09.
- **"Turn left." is dropped by Voice1's turn policy**: `commit_decision` gives `too_short_commit` (`min_speculative_words = 3`, `min_speculative_chars = 10` in `src/voice/turn_policy.py`) and nothing else picks it up. Every two-word command with nothing else going on is lost.
- **"Go to the kitchen. No, the office." does neither.** The kitchen turn started, and 1.7 s later, still with no output, the partial "No, the office." was taken as an explicit interrupt and cancelled it. Its commit was then refused as `interrupt_only`. No trip was asked for at all.
- **"Tell me about the moon." ended the session.** The model called `end_session` and said "Goodbye!". One sample. The talking-over step had nothing to talk over, so it measured only a second battery question.

Each case here is one sample at one hour, against synthetic speech. The misses are Voice1 logic and repeat by construction. The latencies do not, and the moon goodbye may not.

### Changes to the core in this milestone

None.

### In-room checklist for Arlen (not blocking)

- Record the ten baseline prompts to Voice1 from a fixed position, on another device.
- Record the prompt list in your own voice.

## Milestone 1: receivers

**Commit:** see `git log` for "Voice2 M1".

**What changed in the services that move the robot.** Untagged requests, which is all Voice1 and the dashboard send, behave as before: every existing test passes unchanged.

- Motion bridge (`src/control/motion_intent.py`): `heard_at` on any request, a stop mark that starts at the bridge's own start, the check before the slot is filled and again when the motion service takes the entry, and `cancel`, which replies after the running move's own reply has gone out. A stop always stops: one with a bad `heard_at` counts from the bridge's clock instead of being refused.
- One change the plan did not list, found by `test_stop_ordering`: on the stop's tick the bridge threw away whatever waited in the slot. "Stop. Turn left." could put the turn there before the motion service got to the stop, and the turn was lost as `stopped` although it was asked for after the stop. The slot now keeps a request tagged as heard after the stop. Untagged requests are thrown away as before.
- Motion service (`src/robot_motion.py`): services `cancel` every cycle, both in the motor loop and while waiting for the motor board.
- Nav node (`src/ros_nodes/nav_node.py`): `nav_lock` in `nav_status`, a stop mark starting at the node's start, `nav_stop`, and the check in `navigate_to` under `trip_lock` before a trip is created.
- Telemetry: `voice_update` carries `engine`, `"voice1"` unless told otherwise.

**Tests (simulated, against the real receivers):**

- `tests.test_motion_intent`: tagged moves at or before the stop refused, at the socket and when taken; a move heard before a restart refused; bad `heard_at` refused on a move but a stop still stops; a move heard after the stop survives the stop's tick; `cancel` answers at once when idle, and after the move's reply when not.
- `tests.test_robot_motion`: `cancel` ends the running move and leaves the waiting one; `cancel` is heard while waiting for the motor board.
- `tests.test_nav_node`: `nav_stop` ends a driving trip; with no trip it still refuses an older trip arriving later; a trip heard before the node started is refused; untagged trips work after a stop; bad `heard_at` refused on a trip, `nav_stop` still stops.
- `tests.test_stop_ordering` (new): Voice2's `Wheels` against the real motion service with a fake motor board, and the real nav request handler. A newer request takes the wheels mid-move (the older reply is `cancelled`, `work_ended` posted). A stop mid-move ends it, an older request is refused by `Wheels` and by the bridge, and no non-zero wheel command follows. A connection held open from before the stop and released after the stop's tick is refused and turns no wheel. A request heard after the stop moves. `nav_stop` with no trip refuses a later-arriving older trip. "Stop, then go to the kitchen" waits for `nav_lock` to clear and asks once; a lock held past the limit comes back `wheels_busy`.
- `tests.test_voice2_sim`: the two `cancel` cases now run against the real bridge too.

**Broken on purpose, then restored.** Each of these made a test fail: no check when the entry is taken; no check at the socket; the slot keeping nothing after a stop; `cancel` not waiting for the move's reply; no `cancel` while waiting for the motor board; no cutoff in `navigate_to`; `nav_stop` not recording its time.

**Not covered here.** Conversation-level cases belong to the core and its fake robot. Speech-only interruption mid-trip is covered there (`test_stop_talking_ends_speech_and_the_trip_carries_on`). A goodbye during a trip, and a battery question in the middle of a two-step move, are **untested**: goodbye ends a session, which only exists from milestone 2, and a two-step move needs the chain. The fake robot does not check `heard_at`; the core checks it before sending, and the receivers' own checks are tested above. A socket acknowledgment is never evidence of halt: wheels stopping on the robot is milestone 4's secured-wheels check.

### Sim parity, updated

| Case | Fake robot | Real bridge, executor, fake motors |
| --- | --- | --- |
| `cancel` with a move running | cancelled, then the move's own `cancelled` reply first | same |
| `cancel` with nothing running | at once, and the next move completes | same |

### Changes to the core in this milestone

None.

### On the robot

Deployed 2026-12-20 with `scripts/redeploy-robot.sh`. The Pi moved from the `voice-reliability` branch to `voice2`. The only manual write on the Pi was one line, `add8a9d` in `.git/robot-pet-deployed-rev`: that file didn't exist, so the script would have compared against the new HEAD and restarted nothing, leaving the services on voice-reliability's code.

Two things went wrong on the way, both now fixed:

- **A test that depended on timing.** On the slower Pi, the cancel-ordering test saw the two replies in the other order, so the redeploy refused to deploy. The code was right. The test now checks that the move's reply is already waiting when cancel answers, even with a slow send. It still fails when the wait is taken out.
- **The nav bridge crashed on its first tick.** M1 put `nav_lock` in `status()`, but `tick()` also passes that to `nav_update()`, which doesn't take it. Nothing offline built the hub message from `status()`, so 1089 tests passed. `nav_lock` now goes only in the `nav_status` reply, and a test builds `nav_update(**status())`. Navigation was down for about ten minutes while the robot sat idle.

After the deploy (c68a072): the suite passed on the Pi (1090), all services were active with no restarts, `nav_status` answered with `nav_lock: false`, and voice started as Voice1. I sent no motion or navigation command. Whether cancel and the stop marks work on the real wheels is on the in-room checklist.
