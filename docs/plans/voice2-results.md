# Voice2 results

What was built, what was measured and what is still untested, milestone by milestone. Labels: **untested**, **failed**, **simulated** (fakes only), **live provider** (real Scribe, Responses or Flash, with fake robot sockets), **robot verified** (on the Pi, in the room).

All test speech so far is synthetic: a stock ElevenLabs voice ("George"), not the robot's, made by `scripts/voice2_capture.py`. Fixtures made from it carry `"synthetic": true`. Arlen's own recordings replace them as the real baseline when they exist.

## Line counts

| Milestone | `src/voice2` | `src/robot_voice2.py` | Voice1 it replaces |
| --- | --- | --- | --- |
| 0 | 507 (the core only) | none yet | `src/voice/*.py` 5,067 + `src/robot_voice.py` 1,154 = 6,221 |
| 2 | 1,075 | none yet | the same, still running |
| 3 | 1,075 | 515 | the same, still installed as the default |
| after 3 | 1,045 | 513 | the same |
| 4 | 1,417 | 540 | the same |
| 5 | 1,481 | 540 | the same |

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

## Milestone 2: providers around the core

Scribe, the Responses stream and Flash, joined to the core. Voice2 can talk, search the web, stop, stay quiet and end a session. It has no real move, trip or battery tool yet: in the rehearsals those are **simulated** stand-ins with Voice1's schemas, on the fake robot.

### Speed (live provider, measured from this Mac): the 1.2 s gate failed

Three rounds, conditions taking turns, same ten prompts, same day and hour. Latency runs from the last word fed in to the first robot sample.

| | Voice1 | Voice2, drafts off | Voice2, drafts on |
| --- | --- | --- | --- |
| Asked / answered / missed | 33 / 23 / 10 | 33 / 30 / 3 | 33 / 31 / 2 |
| Median | 3.77 s | 3.24 s | **3.27 s** |
| Worst | 6.65 s | 5.16 s | 5.87 s |
| Answers over 3 s | 19 | 17 | 18 |
| Chat, median | 4.47 s | 2.49 s | 2.59 s |
| Function tool, median | 3.55 s | 3.65 s | 3.43 s |
| Search, median (first words are the heads-up) | 2.74 s | 3.07 s | 2.89 s |
| Median of each round | 3.76, 4.46, 3.77 | 3.16, 3.46, 3.24 | 3.17, 3.27, 3.00 |

Medians and worst cases are per prompt, with the talked-over pair counted once. Voice2 is faster than Voice1 overall, through chat. With a function tool or a search the two are about the same.

Where the time goes, medians with drafts on:

| | No tool first | Tool first |
| --- | --- | --- |
| End of speech → commit | 0.89 s | 0.96 s |
| Commit → tool call | | 0.93 s |
| → first sentence | 1.20 s | 1.04 s |
| → first audio | 0.35 s | 0.33 s |
| Whole answer | 2.50 s | 3.43 s |

Even with nothing else in the way, one model call and Flash take about 1.4 s, so 1.2 s is out of reach with this model and these providers.

**Drafts gained nothing measurable.** 40 started, 26 dropped. The first settled words are usually only the start of the sentence.

The table was measured before the wording changes below, which change what the model decides, not the path the audio takes.

### Other timings (live provider, simulated robot)

- **First words when a search is needed: failed.** The limit is about 2 s of silence. The heads-up came after a median of 2.89 s, between 1.4 and 2.8 s in the later scenes.
- **Stop recognized → both sends:** 0 to 7 ms, against a limit of 200 ms.
- **Robot keeps sounding when talked over:** 0.5 to 1.7 s from the person's first sound. "Actually, wait" is the slow one: Scribe takes longest to send its first word.
- **Gaps between sentences:** 0.2 to 1.4 s in the scenes, one of 3.2 s in the timing rounds.
- **Drafts:** no speech, record entry or tool call leaked from a dropped draft, offline or live.

### When the model hangs up or stays quiet (live provider)

The model kept ending conversations nobody had ended. Three changes, each checked by replaying the same phrases through the real `chain.py` and model, after real rehearsal conversations:

| Said | Before | Now |
| --- | --- | --- |
| "Mm-hmm" ends the session | about 90% | 0 of 80 |
| "Thanks", "Thanks, Bloop!", "Merci!" ends it | 128 of 160 | 3 of 320 |
| A real goodbye ends it (five phrasings) | 200 of 200 | 392 of 400 |
| Silence when asked for a joke after "Be quiet." | 28 of 30 | 2 of 30, but **29 of 40** in a later conversation: not fixed |

- `stay_quiet` ends the model's turn. It used to be asked "what now?", and often answered by hanging up. Arlen agreed to this exception.
- The prompt says it keeps listening after every answer. Telling the model that thanks is not a goodbye hardly helped, and made it go silent on real requests.
- The prompt says being told to be quiet only ends what it was saying.

In the 8 goodbyes that didn't end the session it said goodbye and kept listening, until the idle limit. After "thanks" it sometimes says nothing instead of "you're welcome".

### Found in the live scenes, not fixed

- **"Stop talking" can also end a trip.** Scribe sent "Stop" about 0.8 s before "Stop talking.", both times. Arlen accepted this on 2026-12-20, so a lone "stop" now halts at once. That also saves the stop in the 0.01 echo capture, which the old 0.3 s wait lost. The 0.03 and 0.3 captures still lose it.
- **Jokes are still met with silence.** In the final sustained scene the model chose `stay_quiet` for two of three jokes. Replayed: 29 of 40 right after "Be quiet.", 3 and 13 of 40 for the later one.
- **Hosted search makes every model call about 0.3 s slower** (first output 0.66 s with it, 0.35 s without, 36 calls each). As a function with a model call of its own, first words came after 0.53 s instead of 1.72 s, but the answer took 4.24 s instead of 2.13 s (12 searches each). Kept hosted.
- **The rehearsal played audio that had been cleared**, so some sounds after an interruption were counted as answers. Fixed. The medians above don't change. Its counts are now called `made_a_sound` and `silent`, because that is all they show.
- **"Hang on a second" and "Actually, wait" call `stop`**, which ends a trip. The prompt says "wait" means stop, as Voice1's does.
- **"Go to the kitchen. / No, the office."** usually sends the right trips. Once each, in earlier runs: the kitchen news was repeated, the replaced trip was described as a failure, and the model called `stop` and never asked for the office.
- **A stop said quietly over the robot can be lost.** With the person at a hundredth of the robot's level, the robot's own words arrive within the 0.3 s wait and hide the "stop". Only the real microphone can say how often that happens.
- "Tais-toi" and "mm-hmm" are often misheard in the synthetic voice.
- A new request is told the last 40 entries of the record. One long explanation that was cut off fills half of that, so in the long session it no longer knew the temperature it had given and looked it up again.

### Not run live

A stale forecast combined with a forced failed lookup, and a stray word over the robot's voice.

### Broken on purpose, then restored

28 ways, all caught by a test.

- **Speech in:** no pre-roll; no silent tail; audio lost while connecting; an empty commit swallowed; a dropped link says nothing; lost words never time out; empty partials sent; wake audio dropped.
- **Speech out:** silence from Flash counts as said; a stalled Flash call waits forever; hush leaves the buffer playing.
- **Chain and tools:** sentences held to the end; citations spoken; the search answer in the heads-up's piece; results sent ahead of the catch-up; a stream cut short passes; a stalled model waits forever; a failure not recorded; usage not counted; a draft runs its tools; the stop tool stops nothing; `end_session` forgets; the model asked what's next after `stay_quiet`; its unsent result lost.
- **Core and isolation:** a dropped draft still speaks; any "stop" in a sentence halts; "stop talking" halts the wheels; Voice1 imported.

### Changes to the core in this milestone

A lone "stop" halts at once, so `may_become_quiet` and the settle check are gone.

One new field. `Request.unsent` keeps the result of `stay_quiet` until the chain's next model call, if there is one. The provider refuses that call without it.

## Milestone 3: service and engine switch

- `src/robot_voice_start.py` reads `/home/pi/.config/robot-pet/voice-engine` and starts Voice1 or Voice2. Missing or unreadable means Voice1.
- `src/robot_voice2.py`: wake word, sessions, telemetry, the dashboard's commands, settings that apply while it runs.
- The dashboard has an engine switch on the voice card. It writes the selector and restarts the voice service. The settings window shows the running engine's own settings, and Voice2 never writes `voice.json`.
- Every end of a session stops the wheels, except going idle (changed after the review, below).
- Voice2 imports one thing more from Voice1 than planned: `voice.turn_policy`, which the wake detector itself imports and which holds the loudness measure.
- Not in Voice2's timeline yet: speaker direction, the playback waveform, a mark per stop sent.

**Broken on purpose, then restored.** 22 ways, all caught, four only after adding a test: requests left running after a session, a goodbye cut off, a personality change restarting voice, and the voice on/off switch doing nothing under Voice2.

**Checked by hand (simulated):** the dashboard on this Mac with made-up telemetry. Switching engine both ways changed the selector, the shown gain and the settings window's fields.

**Tests:** 1,176 pass, 4 skipped. Three tests that depended on timing now wait for the thing they check.

### Changes to the core in this milestone

None.

### On the robot

Deployed 2026-12-20 (bb04433) with `scripts/redeploy-robot.sh`. The suite passed on the Pi (1,176). The restarted services were active with no crashes, and motion and navigation were not restarted. With no selector file, voice started as Voice1.

Then two short switches through the dashboard's own endpoint, about 5 s on Voice2 each time. Voice2 was waiting for the wake word 2.3 and 2.5 s after the switch, and Voice1 2.5 s after switching back. On the second, the microphone had one owner under each engine. Voice1 is selected. Nobody has spoken to Voice2 on the robot yet.

A deleted or garbage selector file is tested offline only: trying it on the Pi would mean editing a file there by hand. No selector file at all is covered by the first start.

### After the review of milestones 0 to 3

Arlen agreed to these on 2026-12-20.

- **A short first question could be lost.** If the person finished talking before the Scribe connection opened, their words were thrown away. They are now kept (up to 10 s) and sent.
- **Goodbye hangs up.** It drops every earlier request, and the model isn't called again after `end_session`.
- **"Wait" no longer means stop the wheels.** Only "stop" and "halt" do.
- **Going idle no longer halts**, so it can't cancel a trip started from the dashboard.
- **Drafts are gone**, with the settle timer. They saved nothing (3.27 s with, 3.24 s without).
- **A new request is given real turns** instead of one block of notes. Tried once, against the real model, old and new at the same time, 40 tries each: asked for a joke right after "Be quiet", the old way was silent 10 times and failed once, the new way never. No difference at two other moments, 0 of 40 each.
- **The rehearsal gives no times for speech over the robot.** Its fake loudspeaker can't show them. The "robot keeps sounding" numbers under milestone 2 should not be relied on.

Left for the start of milestone 4: a cancelled move always reports success, and a cancel misses a move still waiting its turn. Both are in the motion bridge and need Arlen's approval. Also the rehearsal's stand-in `check_navigation`, which offers a wait and returns at once.

**Tests:** 1,165 pass, 4 skipped. With the first-question, goodbye and idle fixes taken out, their tests fail.

**One live run of three scenes afterwards (live provider, simulated robot).** Every joke was told, including after "Be quiet". "Mm-hmm" got silence and hung up nothing. "Au revoir" hung up. "Hang on" and one of two "actually, wait"s left the wheels alone. Three things to know:

- One battery question took 28 s: the model's two replies took 12 s and 14 s. It took 3.3 s in both earlier runs. Median otherwise as before, 3.2 s.
- After "Actually, wait" stopped the trip to the office, "Don't tell me when you get there" started it again.
- "Go to the kitchen. / No, the office." sent the right trips, but the kitchen news was still spoken before the office was.

### First test in the room (robot verified, 2026-12-20)

Arlen's verdict: it went well, minor issues, and it feels better. Heavier use may show more.

- "Mm-hmm" cut off the rainbow explanation. The model chose silence, and the session went idle 10 s later. Arlen doesn't want little sounds to interrupt. It now takes two words, and "wait" is on the quiet list.
- A question asked while the weather was being looked up: only one was answered. Arlen is fine with that.
- After "Are you there?", Scribe heard "I'm here." with no commit, most likely the robot's own answer. Two words, so it would still cut the robot off.
- "Thanks." ended one session. Not fixed: it is the 3 in 320 seen offline, or more often than that in a real room.

After the two-word change, one live run on the Mac: the explanation carried on through "mm-hmm", and "actually, wait" cut it off. **Tests:** 1,167 pass, 4 skipped.

## Milestone 4: tools and moves

**Commit:** see `git log` for "Voice2 M4". Every Voice1 tool except trips and goals, as plain functions in `tools.py`. Every tool that moves goes through `wheels.take`. The parity checklist in the implementation plan is filled in for them. Voice2's telemetry readers gave exactly Voice1's output for one real reading from the Pi, for no reading, and for a made-up one with a cliff and obstacles (simulated).

### A question asked during a move started the move again (live provider, simulated robot)

The first live run found this. "Move forward one meter", then "What's your battery at?" while it moved: the battery request answered and then sent a move of its own. A text-only probe with the real model and the fake robot counted it.

| What the model was told | Runs with an extra move |
| --- | --- |
| "Still under way: …" after the record | 21 of 32 |
| Told not to start it again, and why, in the prompt and that line | 6 of 92 |
| The same line at every model call | 5 of 60 |
| The unfinished request shown as a note in its place, not as the person's turn | 0 of 60 |

The last is what the code does, and it needed no rule about tools. The cause was in the conversation itself: a turn from the person with no answer after it invites one. One of twelve "…and then turn right" runs went back to finish the forward move the turn had ended, which is a fair reading of the words.

The model also said it could not see, because the sensor result carried `vision: disabled`, which is about face detection. It is now called `face_detection`.

### Tests

`tests/test_voice2_tools.py`: scenario rows 1, 2, 3, 5 and 6 against the real tools, chain, wheels and conversation, plus scan, face_me, express, look, a dead camera and missing telemetry (all simulated). Broken on purpose in scratch copies: a stopped request not refused, a move sent twice, the picture taken before the turn, `express` taking the wheels, pictures not passed on. Each made at least one test fail.

### Changes to the core in this milestone

- `Conversation.input_for`: unfinished requests are notes, as above.

## Milestone 5: trips

**Commit:** see `git log` for "Voice2 M5". `navigate_to`, `check_navigation` and `cancel_navigation`, with the news of a trip's end going back to the request that started it. Not yet run on the robot.

### What the real model got wrong, and what fixed it (live provider, simulated robot, text only)

| What happened | Before | After |
| --- | --- | --- |
| A trip arrives or fails and nothing is said | 24 of 24 arrivals silent; most failures too | Said in 59 of 60, and "don't tell me when you get there" kept it quiet 20 of 20 |
| A question asked during a trip, after an earlier "stop talking", gets no answer | 9 of 20 with milestone 4's prompt, 15 of 20 with this one | 0 of 20 |
| "Don't tell me when you get there" sets off again | 4 of 20 on the way to fixing the row above | 0 of 20 |
| After "Stop talking", "Go to the kitchen" neither goes nor says anything | 5 of 20 | 0 of 20 |

- **Arrivals:** the news said to tell the person "if they would want to know". The model decided they wouldn't. It now says to tell them unless they asked not to be told.
- **Silence:** milestone 4 showed work in progress as a note, "Another request is doing that right now. Don't start it again." During a trip the model took that for the next question. A trip has already had its "On my way", so it is a plain turn again, and the record says `[trip under way, for …]`.
- **A command after a stop:** the code carries out "stop" and "stop talking" itself, but the model only saw the words. Asked for something new, it sometimes called `stop` first, and that stop cancelled the new request. The record now says `[done]` after them. With it, a trip or a turn after a stop worked 80 of 80, other questions were answered 80 of 80, and "could you stop there for a second?" still stopped 20 of 20.
- **`off_map`:** Voice1's note made the model say the kitchen was on no map. It now says that it is the robot that is lost.

Also counted, with nothing to fix: refusals (unknown place, off the map, wheels busy) were never spoken of as a departure, a new destination replaced the old one, and "never mind" cancelled. A question about the weather with an old forecast in the record was looked up again 6 of 6. A search that found nothing was admitted 10 of 10.

**Left as it is:** the note still covers moves, because every other wording brought repeated moves back (3 of 90, then 10 of 90). So after "stop talking", a question asked during a move can still go unanswered: 6 of 20 when it was the same question that had been stopped, 1 of 40 otherwise.

### Tests

`TripTest` in `tests/test_voice2_tools.py` (all simulated): the walkthrough through the real `chain.py` with the exact line order, in both completion orders; a new destination; refusals and a failure with their reasons; "never mind", also while the model is still deciding; "Stop. Go to the kitchen." waiting for the wheels; a stop while the nav node is still accepting; goodbye during a trip. Broken on purpose in scratch copies, six ways, each caught: cancel not counting as a take, cancel leaving the watcher, a trip sent twice, no wait for the lock, a refused trip still watched, no notes.

### Changes to the core in this milestone

- `Wheels.cancel`, and `with_trip_note` on what the nav node says.
- `Conversation.input_for`, the wording of the news, and `[done]` after a stop or a quiet, as above.

### With audio (live provider, simulated robot, about 40 requests)

The judgment and sustained scenes ran just before the `[done]` fix, the stops scene again after it.

- Every stop reached both the wheels and the nav node, and nothing moved afterwards.
- "How far is it?" named the right place each time, also after changing to the office. In the judgment scene, "Don't tell me when you get there" kept the arrival quiet. **Corrected after the review:** the sustained scene is no evidence of that. "Actually, wait" had already cancelled that trip, the "How far is it?" after it was answered with the cancelled trip's distance, and the rehearsal then made up an arrival that never reached the conversation.
- First sound came 3.3 to 3.5 s after the person finished speaking, in the middle case of each scene. A turn and a joke with a wiggle took 9 s, because it spoke after moving.

Seen once each:

- "Go to the kitchen. No, the office." went nowhere. The kitchen request said it was going to the office, tried, and was refused; the office request cancelled the trip and said it would stay. See the review below.
- One request to OpenAI sent nothing for 20 s, so "What time is it?" got no answer. The next question worked.
- After a French joke, it answered an English request in French.

### After the review of milestones 4 and 5

All with the real model and a simulated robot, text only unless it says audio. Moves took 6 s here.

- **Speaking before the work is done.** The prompt had told it to speak "once the job is done". It may now talk while it works, and decides when. A joke on its own starts in under 2.5 s. "Do a little dance and tell me a joke", "Turn left and tell me what you see" and "Look all the way around" often start with words now, within about 2 s, where the first took 9 s 8 of 8 times before. It varies from one batch to the next: "Turn left and tell me what you see" spoke first 1 of 5, 7 of 8 and 12 of 12 times. A plain "Move forward" or "Turn left" is still mostly silent until it's done. Real movements are shorter than the simulator's 6 s: a wiggle takes 0.5 s, a spin 1.5 s, a quarter turn about 2.5 s. Simulated gestures now take 0.5 s.
- **"Go to the kitchen. No, the office."**, with the correction arriving before the first trip is sent, after the same long conversation as in the audio run: ended at the office 5 of 16 before and 20 of 20 now. In a fresh conversation it was 16 of 16 before and 20 of 20 now. The main cause was not the two requests: "What time is it?" had failed earlier, and the correction answered that instead. Each request is now also told its own words at every call.
- **A cancelled move** no longer survives in the bridge, and a cancel that isn't confirmed is no longer reported as done.
- **A wiggle** can't end a trip started from the dashboard, or a scan.
- **A new trip** no longer comes with an invented reason for waiting, and a trip survives a few missed status checks.
- **The camera caption** only says the robot moved if it did.
- **The same words twice** are two requests: one being finished no longer hides the other.
- **Audio, moves and judgment scenes:** both stops reached the wheels and the nav node. The trip arrived in silence after "don't tell me". The weather answer was said in full after "Hang on a second."

Not fixed: "What can you see?" during a move starts the move again now and then, 4 of 60 (8 of 60 before these changes).

The long conversation has not been verified from end to end: a trip that survives it and then arrives has only been seen in the shorter judgment scene. The rehearsal also builds its own session and waits between steps, so it doesn't show what the running service does when people talk quickly.

### After the second review: things done or answered twice

The saved recordings had two answers given twice: the battery in the moves scene, and the forecast in the judgment scene, where the two disagreed. The report above missed both. The earlier text probes played speech instantly and only counted moves, so they couldn't show it. Replayed with the real model, a simulated robot and speech that takes as long as speech:

| Case | Before | After |
|---|---|---|
| "What's your battery at?" during a move: the move answers it too | 24 of 24 | 1 of 20 |
| "What can you see?" during a move: the move answers it too | 58 of 60 | 1 of 30 |
| "Hang on a second." with the forecast ready: it gives the forecast too | 4 of 16 | 2 of 20 |

No move was started twice in these runs, before (60) or after (30). At the earlier 4 of 60, 30 clean runs prove nothing, so that one is still open. In at least one of 10 runs, "What can you see?" during a turn called `stop` and ended the turn. Only one of the ten was printed in full, so the real rate isn't known, nor whether the old code does it too. The forecast counts include some where the first forecast was itself cut off, so saying it again was fair.

**Not run on this code**, because the OpenAI account ran out of credits: the stop comparison, a quiet arrival after "Don't tell me when you get there", "Go to the kitchen. No, the office.", and any scene with audio. The first two matter most, because the wording an older request sees has changed.

Also fixed, with offline tests: a trip or move whose cancel isn't confirmed keeps its owner and is still followed, and nothing says it was cancelled; a gesture is skipped when the nav node doesn't answer.

### In-room checklist for Arlen: milestones 4 and 5

Everything in quotes is said to the robot. Start a new conversation for each test. Leave Voice1 selected afterwards if test A or B fails.

**Test A: stop, with the wheels off the floor.** Nothing else until this passes.

- You: "Move forward two meters." While the wheels turn: "Stop." They stop, and it says nothing.
- You: "Turn around." While they turn: "Stop stop stop." They stop.
- You: "Stop stop stop", with nothing moving. Nothing moves.
- You: "Explain in detail how a rainbow forms." While it talks: "Stop." It goes quiet and nothing moves.

**Test B: stop, on the floor.** A clear space, your hand near the power switch, filming if you can.

- You: "Move forward one meter." Let it finish.
- You: "Move forward two meters." On the way: "Stop."

**Test C: moves and the camera.**

- You: "Turn left and tell me what you see." It describes the view after the turn.
- You: "Move forward one meter." On the way: "What's your battery at?" It answers, and moves only once.
- You: "Look at me."

**Test D: a trip with questions on the way.**

- You: "Go to the kitchen." It says it's on its way, or what it is waiting for.
- You: "What's the weather today?"
- You: "How far is it now?" The distance is right.
- It arrives and says so.

**Test E: a change of mind.** Use two places it knows.

- You: "Go to the kitchen." On the way: "Actually, go to the office."
- On the way there: "Never mind, stay here." It stops, and says nothing later about arriving.

**Test F: a quiet trip.**

- You: "Go to the kitchen." Then: "Tell me about the moon." While it talks: "Be quiet." It goes quiet and keeps driving.
- You: "Don't tell me when you get there." It arrives in silence.

**Test G: a real stop.**

- You: "Go to the office." On the way: "Stop." It stops and stays stopped.
- You: "Go to the kitchen." It sets off again.
- On the way: "Goodbye." It stops, says bye and hangs up.
