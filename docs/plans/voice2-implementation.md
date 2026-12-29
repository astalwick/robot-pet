# Voice2 implementation plan

This is the build order for the [Voice2 architecture](voice2-architecture.md). The [verification plan](voice2-verification.md) says how each part is tested. Read all three, then read the core, before writing code.

## The job

The core of Voice2 is already written: `src/voice2/conversation.py`, `speaker.py`, `wheels.py` and `words.py`, about 480 lines, with `tests/test_voice2_core.py`. It has only ever run against a fake model, fake audio and fake sockets.

Your job is to build everything around that core, on the `voice2` branch, one milestone at a time, without changing Voice1 and without ever moving the robot's wheels yourself. Milestones 0 to 3 end with a Voice2 that Arlen can switch to and talk with. **Then you stop.** Milestones 4 onward start only when Arlen says go.

Voice1 stays the default engine until the last milestone.

## Rules for the work

**Start from the idea.** The architecture opens with five sentences: the conversation is continuous, requests are independent, speech is interruptible, work produces new information, and the model decides what to do with it. Most behaviour you are tempted to code is the model's job once it has been told what happened. Before you write a special case, ask whether telling the model would do.

**Respect who owns what.** The architecture's responsibilities table says which part owns which job. Change code inside a part as the work needs. Stop and ask Arlen before adding a new part, a new kind of request lifetime, or anything that makes one part reach into another's responsibility.

- The core is a first draft, and the real providers will show where it is wrong (Scribe's partials, Flash's timing, the Responses event order). Expect it, write down what you saw, fix it, and say what you changed and why in the results file.
- When the code and the architecture disagree, find out which is wrong before changing either. Update the document in the same commit as the code.
- Do not add lists of words that mean "carry on" or "I'm interrupting", or rules about when the model may speak. The model reads the words and the record.

**Code style.** The repo's `CLAUDE.md` applies to every line: simple, flat, minimal, readable names, no abstractions before the third use, no defensive checks for states that cannot happen, real handling of sockets, hardware, subprocesses and files. Breaking one of its rules needs Arlen's approval. These are approved by this plan and need no further ask:

- The three stateful classes `Conversation`, `Speaker` and `Wheels`.
- The constructor arguments they already take, and passing the OpenAI client, provider URLs and socket paths in where the service builds them.
- One shared test helper module, `tests/voice2_sim.py`.
- Source copies from Voice1 in place of shared helpers.

Anything else that would break a rule: do the version that follows the rules, or stop and ask.

**Keep it small.** The results file records the line count of `src/voice2` and `src/robot_voice2.py` next to the Voice1 files they replace, at every milestone.

**Voice1 is frozen.** Never edit a file under `src/voice`, `src/robot_voice.py`, `config/operational_system_prompt.md`, `config/agent_system_prompt.md`, `config/shared_robot_guidance.md`, or an existing Voice1 test. Before each milestone commit, confirm that `git diff 5739fae --stat` shows none of them and that every existing test still passes. The last milestone is the one exception.

**Decisions are closed.** The thirteen decisions and the author's choices in the architecture are settled. If one turns out to be wrong in practice, stop and say why. Do not quietly build something else.

**Safety.** These come from Arlen's verification plan and are not negotiable.

- Use consented test speech only. Keep audio local and credentials out of artifacts.
- Offline tests use no credentials, real robot sockets or actual hardware.
- The live rehearsal runs with only fake robot endpoints. No production motor access, including via the agent.
- A socket acknowledgment is never evidence of halt.
- You never send a motion or navigation command to a real robot socket. Not from a test, a script, the dashboard or a shell.
- Anything that moves wheels, or needs a person speaking in the room, goes on the in-room checklist for Arlen.

**Keys.** `ELEVENLABS_API_KEY` and `OPENAI_API_KEY` live in `/home/pi/.config/robot-pet/voice.env` on the Pi. Read them from the environment. Never print them, commit them, or write them into fixtures, logs or the results file. Do not change the configured OpenAI model or the list of model choices.

**Git.** Commit once per milestone on `voice2`, after its exit criteria pass. The first commit includes the three plan documents and the core as Arlen approved it. Redeploy fast-forwards the checked-out branch from its upstream, so push `voice2` to origin with its upstream set when a milestone needs to reach the Pi. Never push to `main`, merge, or open a pull request.

**The Pi.** You may redeploy, restart services and read logs. Until Arlen has passed the stop check on secured wheels (milestone 4's checklist), Voice2 is never left selected. Switch to it for a startup check of under a minute, switch back, and confirm from telemetry that Voice1 is armed before you leave.

**When to stop and ask.** The end of milestone 3. A new part, a new kind of request lifetime, or one part reaching into another. A needed change to Voice1. A receiver change beyond the ones listed in the architecture. Voice2 slower than Voice1. A test that can only pass by weakening the idea or one of its settled details. Otherwise keep going.

## What to read first

| File | Why |
| --- | --- |
| `CLAUDE.md` | The coding rules. |
| `src/voice2/*.py`, `tests/test_voice2_core.py` | The core you are building around, and the behaviour it promises. |
| `src/robot_voice.py` | The service shell Voice2 needs its own version of: config polling, command socket, wake loop, session lifecycle, telemetry, LEDs, timeline. |
| `src/voice/elevenlabs_io.py` | Scribe and Flash protocols, URLs, settings and constants to carry over. |
| `src/voice/assistant.py`, `stream_openai_words` | How Voice1 calls Responses streaming, chains with `previous_response_id` and passes hosted web search. |
| `src/voice/tools.py`, `src/voice/agent_runner.py` | The domain logic to copy and adapt. |
| `src/control/motion_intent.py`, `src/robot_motion.py` lines 760 to 845 | The pending slot, the stop fast path and the stop tick. |
| `src/ros_nodes/nav_node.py`: `on_nav_lock`, `status`, `handle_request`, `navigate_to`, `cancel_goal` | Trip handling and where the lock lives. |
| `src/drivers/respeaker.py` | Playback: `begin_playback`, `write_output`, `end_playback`, `stop_playback_now`. |
| `src/config/voice.py`, `src/telemetry/messages.py` `voice_update`, `src/robot_web_dashboard.py` voice hooks | Settings, wire format and dashboard patterns to follow. |
| `scripts/redeploy-robot.sh`, `systemd/robot-voice.service`, `pyproject.toml` | Deploy path, unit and package list. |
| `tests/test_elevenlabs_io.py`, `tests/test_respeaker.py`, `tests/test_motion_intent.py`, `tests/test_nav_node.py` | Existing test style for providers, audio and receivers. |

## The results file

Keep `docs/plans/voice2-results.md` up to date as you go. For each milestone it records the commit, the tests run and their counts, live rehearsal numbers, each scenario from the verification plan labelled untested, failed, simulated, live provider or robot verified, the break-the-test checks you ran, any change to the core and why, and the in-room checklist for Arlen. Report failures as failures. An honest "untested" is worth more than a hopeful "simulated".

## Milestones

Each milestone ends with: its tests written and passing, the whole suite passing the way the redeploy script runs it, the Voice1 freeze check clean, the results file updated, and one commit.

### 0. Ground truth

Build the test bench before the engine, and find out where the core's guesses about the providers are wrong.

- `tests/voice2_sim.py`: a fake Scribe feed that replays recorded message sequences; a fake Responses stream that replays real event shapes; a fake Flash that returns a distinct sample block per phrase; an output device whose real callback is advanced one block at a time; fake motion and nav endpoints on temporary Unix sockets. Start from `FakeAudio` and `FakeRobot` in `tests/test_voice2_core.py`: move them here when a second test file needs them, and make the motion endpoint model the real bridge's single pending slot, busy reply, immediate stop acknowledgment, and a `cancel` that replies only after the running move has ended.
- `scripts/voice_rehearsal.py`: feeds WAVs at speech speed through an engine with real providers and fake robot endpoints, and records timings, transcripts, tool events and the audio returned. It takes `--engine voice1` or `--engine voice2`. It refuses to start if a robot socket path is under `/run/robot-pet`.
- Test speech: synthesize the prompt list in the verification plan with a stock ElevenLabs voice, not the robot's. Keep the WAVs in a git-ignored folder. Capture real Scribe message sequences for them and commit the sanitized sequences as fixtures, marked synthetic.
- Capture real Responses event sequences for a plain answer, a function call with arguments split across events, a hosted web search with a preamble, an image input and a failure. Commit them sanitized.
- From those captures, settle the hosted search protocol the chain relies on: the order of `response.web_search_call.in_progress`, `response.web_search_call.completed` and `response.output_text.delta`, how a delta names its output item, and whether the model emits any text before a search starts. If it does not, the "let me check" line will never come from the prompt alone. Write that down and ask, rather than tuning the prompt.
- Run the rehearsal against Voice1 and record its numbers as the first baseline.
- Add `voice2` to the package list in `pyproject.toml`.

**Exit.** The sim's fake motion endpoint is checked against the real `MotionIntentBridge` and executor with fake motors. Voice1 rehearsal numbers are in the results file. The results file lists what the Scribe captures say about the core's assumptions: how "stop talking" arrives as partials and how long after "stop", whether partials are cumulative, and whether 0.3 s is the right settle time.

**For Arlen.** Record the ten baseline prompts to Voice1 from a fixed position on another device, and record the prompt list in your own voice. Neither blocks the next milestones.

### 1. Receivers

The changes listed under "Receiver changes" in the architecture, and nothing more.

- Motion bridge: `heard_at`, `_latest_stop_at`, the two cutoff checks, `cancel` replying after the move has ended, the `clock` argument.
- Motion service: service `cancel` each cycle.
- Nav node: `nav_lock` in status, `latest_stop_at`, `nav_stop`, the `navigate_to` cutoff.
- `voice_update` gains `engine`, defaulting to `"voice1"`.

**Tests.** Extend `tests/test_motion_intent.py`, `tests/test_robot_motion.py`, `tests/test_nav_node.py` and `tests/test_telemetry_messages.py`. Add `tests/test_stop_ordering.py` for the cases in the verification plan's "Stop ordering" section, run through the real bridge, the real executor with fake motors and the real nav request handler. Then run `Wheels` from the core against the real bridge with fake motors: a take during a move, a halt during a take, and a take after a halt.

**Exit.** Every existing receiver test passes unmodified. The held-command case shows no movement at the motor command output.

**On the Pi.** Check out `voice2` and redeploy while the robot is idle: a change under `src/telemetry` makes the redeploy script restart every robot service. Confirm they all come back and `nav_status` shows `nav_lock`.

**For Arlen.** With Voice1: ask for a move, say stop, ask for a trip, cancel it. Everything should feel exactly as before.

### 2. Providers around the core

The first end-to-end Voice2, running in the sim and the rehearsal. No robot tools yet.

- `scribe.py`: events onto the queue. Never an empty partial or commit. Every run of partials ends in `commit` or `lost_input`.
- `flash.py`: `synthesize(text)`. A call that ends with no audio raises.
- `chain.py`: `think(request, model_input)`, following the outline in the architecture. About seventy lines. It ends when a response asks for no function calls; catch-up alone never starts a model call. Before every model call after a request's first, once the tool results are in, it calls `conversation.catch_up(request)` and sends what that returns ahead of them. It starts a new piece (`request.piece += 1`) when a hosted search finishes part-way through a response.
- `tools.py` with the tools for this milestone: hosted web search, `end_session`, `stop`, `stay_quiet`.
- `usage.py`, `config/voice2.py`, `config/voice2_system_prompt.md`.
- The import isolation test.

**Tests.** The "Speech in", "Thinking" and "Speech out" sections of the verification plan, plus scenario rows 7, 8 and 9, and the contextual-judgment conversation through the real `chain.py` with a fake model stream. A held search with a second question asked meanwhile, in both completion orders, through the real `chain.py` this time. The stop and quiet tables replayed from the recorded Scribe fixtures. The three talking-over cases in the verification plan, which decide whether one word stays enough to cut the robot off. Then the rehearsal: Voice1 and Voice2, same WAVs, interleaved.

**Simulated until the real tools exist.** Anything in this milestone that moves (the judgment conversation's trip, the movement prompts in the rehearsal, the sustained session) runs on stand-in tools against the fake endpoints. Label those results simulated. They are not evidence of tool parity: milestones 4 and 5 run the same cases again through the real tools in `tools.py`, and only those runs count.

**Exit.** Voice2's median from end of speech to first meaningful audio is at most 1.2 s and no slower than Voice1's. Gaps between sentences, time to the first words when a tool is slow are reported as their own numbers. A slow-tool request with more than about 2 s of silence before its first words fails the rehearsal. Stop recognition to both sends written is under 200 ms. If the 1.2 s median is missed but Voice2 is faster than Voice1, record the gate as failed, say where the timeline shows the time going, and keep going. If Voice2 is slower than Voice1, stop and ask.

### 3. Service and engine switch

Voice2 as an installed service.

- `robot_voice_start.py`, `config/voice_engine.py`, `robot_voice2.py`.
- The systemd unit starts the launcher. The redeploy script restarts the voice service for Voice2's files, with `tests/test_redeploy_robot.py` updated to match.
- Dashboard: the running engine shown from telemetry, the switch control, and settings that follow the running engine.
- Seeding `voice2.json` from `voice.json` on first start.
- Session end is a halt, including on service stop, unless it ended by going idle. A session does not go idle while a request is under way.

**Tests.** The launcher with a missing, invalid, `voice1` and `voice2` selector. The service shell's wake, talk now, end session, idle and re-wake paths against the sim. Seeding never writes `voice.json`. Dashboard handlers for engine and settings.

**Exit.** On the Pi: confirm the `pi` user may restart `robot-voice.service` without a password, which `setup.sh` provisions. Select Voice2, see `engine: voice2` armed in telemetry and one mic owner, switch back, see Voice1 armed. Then a deleted selector and a garbage selector both start Voice1.

**For Arlen.** Switch to Voice2. Wake it, have a short conversation in English and French, ask the weather and ask something else while it searches, interrupt it, say "stop talking", say goodbye, wake it again, switch personality. Switch back to Voice1 and check a conversation there. Voice2 cannot move the robot yet.

### Stop here

Write up in the results file: what works, what the real providers changed in the core, the latency numbers, the line counts, every change to the core and why, and every place you wanted a special case and what you did instead. Then wait.

Arlen reads the core again, uses Voice2 for a while, and decides whether it is the clean thing they asked for. Nothing below starts without their go.

### 4. Tools and moves

- `tools.py` with every Voice1 tool, adapted, except trips (milestone 5) and goals (milestone 6). Every wheel tool goes through `wheels.take`. Fill in the parity checklist below.
- `scan` is a loop in `tools.py`: one `wheels.take` per turn, a look after each, and each view labelled with its heading. Keep Voice1's capture of the first view before turning, and turn back to the starting heading when a sweep is cut short.
- `express` skips its wiggle whenever the wheels are working, so a gesture never ends a move or a trip.
- Camera results returned to the chain after motion.

**Tests.** Scenario rows 1, 2, 3, 5 and 6, row 7 again now that something can be moving, and the break-the-test checks for a delayed reply and a duplicate move. Rehearsal: an interruption during a held move, with fake endpoints.

**Exit.** A battery question is answered in the sim while a move reply is held. After a halt no earlier request can produce a send, in any of the delayed cases. A fresh command after the halt works once.

**For Arlen.** The stop check, wheels secured off the floor first: say "stop" during a move, during speech, and "stop stop stop" with nothing moving. Then on the floor on a clear course with an independent cutoff and video. Abort on a missed stop or unintended motion. Until this passes, Voice2 is not left selected.

### 5. Trips

- `navigate_to` through `wheels.take`. `check_navigation` reads status and returns at once.
- `cancel_navigation` through a small `Wheels.cancel(request)`: release the wheels the way a take does and send `nav_cancel`. It is not a stop and sets no stop mark.
- The prompt for news coming back, and the `stay_quiet` choice, checked with the real model.

**Tests.** Scenario row 4 in both completion orders, with replacement and refusal. "Stop, then go to the kitchen" meeting `wheels_busy`. Goodbye during a trip. Rehearsal: the Longueuil weather run with a stale forecast in context, a forced unavailable lookup, and the judgment conversation and sustained session from milestone 2 again, now through the real tools.

**Exit.** The walkthrough in the architecture runs through the real `chain.py` in the sim with the exact line order asserted. A refused trip is never spoken of as a departure.

**For Arlen.** Five conversations during trips: a follow-up question before arrival, a held route, a new destination, "be quiet" mid-trip, and a real stop.

### 6. Goals

Agree the design with Arlen first. The architecture has a sketch and one open question. Do not start from Voice1's agent runner and work backwards.

**For Arlen.** "Find something red." Talk to it while it searches. Stop it.

### 7. Acceptance

- Section C of the verification plan, the parts that do not need a person: installed startup, settings, usage, rollback and selector persistence across restart.
- A final interleaved rehearsal of all three conditions and the full report from the verification plan's "Performance and reporting".
- The results file complete, with every scenario labelled.

**For Arlen.** The remaining in-room list: the baseline recordings against Voice2, all tool capabilities by real request, and Voice1 to Voice2 to Voice1 with a real conversation after rollback.

### 8. Delete Voice1

Done on 2026-12-28, on Arlen's word. Voice1's config module went too: what Voice2 used of it now lives in `src/config/voice2.py`, and Voice2 no longer seeds its settings from `voice.json`.

Only on Arlen's explicit word, after they have lived with Voice2. Remove the Voice1 engine, its prompts, its tests, the launcher and the selector. The leaf modules Voice2 imports from `src/voice` stay. One engine remains, and nobody maintains two.

## Parity checklist

Fill this in during milestones 4 to 6 and keep it in the results file. One row per Voice1 capability, with what Voice2 does and any intended difference.

| Voice1 capability | Intended difference in Voice2 |
| --- | --- |
| `end_session` | A halt, every other request dropped, then the session ends. |
| `express` | Skips the wiggle while the wheels are working. |
| `look`, `check_health`, `where_am_i`, `inspect_speaker_direction`, `create_place` | None. |
| `look` | Telemetry's `vision` is called `face_detection`: the model took "vision: disabled" for a dead camera. |
| `move`, `turn`, `face_me` | Go through `wheels.take`. |
| `scan` | A loop of `wheels.take` turns and looks. Captures the first view, labels each view with its heading, returns to the starting heading after a partial sweep. |
| `stop` | Runs the halt. Nothing is said afterwards. |
| `navigate_to` | Goes through `wheels.take`, which waits once on the nav lock. Arrival goes back to the chain. |
| `check_navigation` | Returns at once. |
| `cancel_navigation` | Through `Wheels.cancel`. Ends the trip without a stop. |
| `start_goal` | Designed in milestone 6. No canned finals. |
| Hosted web search | Same tool. |
| Post-motion camera and sensor attachment, stall and safety hints | None. |
| Trip notes | None tells the model to wait on `check_navigation`. `off_map` says it is the robot that is lost: the model took it for the place. `wheels_busy` has a note. |
| Personality cards, voice, wake word, chimes, DoA | Shared as they are. |
| Usage and cost | Voice2's own totals, same wire format. |

## Rollback

Selecting `voice1` returns to Voice1 with the receiver changes still in place, which leave Voice1's requests untouched. That is the ordinary rollback until milestone 8.

To remove everything, check out `ros2-nav2` on the Pi, which is the baseline 5739fae, and redeploy. Do not use `main` for this. It is 125 commits behind the baseline and would take the navigation work with it.
