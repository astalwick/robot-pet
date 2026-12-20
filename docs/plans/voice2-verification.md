# Voice2 verification

**Acceptance plan, no results claimed.** It goes with the [architecture](voice2-architecture.md) and the [implementation plan](voice2-implementation.md). Baseline is Voice1 at 5739fae. Results go in `voice2-results.md`. The decisive test is a second audible answer while the first motor connection is still waiting.

The core's behaviour is already written down in `tests/test_voice2_core.py`: the walkthrough, the record and catch-up, stop, quiet, talking over, pieces of speech, read-ahead, drafts and taking the wheels, against a fake model, fake audio and fake sockets. The scenarios below are tests to write around them. A scenario that seems to need a special case in the core is a question for Arlen, not a reason to add one.

Who does what: the implementing agent runs sections A and B and the parts of C that need no person. Arlen runs everything that moves wheels or needs someone speaking in the room. The agent never sends a command to a real robot socket.

## First establish evidence

1. Play the same ten prompts to Voice1 from a fixed position. Record the room from another device. Include cold wake, warm questions, quiet speech, English, French, short commands, a pause, a live search and barge-in. Mark the last human word, first intelligible reply and first substantive answer on the same recording. Keep missed requests in the denominator. Voice1 does not change during this work, so this can be recorded at any point before the final comparison.
2. Capture actual Scribe messages and timings, especially repeated stop, a single stop, negation, "stop talking", French, echo, speech over playback and a split utterance. Use consented test speech only. Keep audio local and credentials out of artifacts. Retain sanitized message sequences as fixtures, including revised partials. Never assume how recognition splits the words.
3. Record the exact service revision and interpreter, provider model IDs, voice ID, effective endpoint settings, device gains and test conditions. Verify imports in the actual runtime including Pillow via robot_nav. Do not compare Voice1 dashboard time-to-token with Voice2 room audio.
4. Write down the expected commands, spoken facts, order and deadlines before running each trial. One small local event list per run and an output WAV suffice. Link each line to its request. Keep full runs, including failures, outside the dashboard's short rolling window. No file I/O inside device callbacks.

**Test speech.** Until Arlen's recordings exist, the agent synthesizes the prompts below with a stock ElevenLabs voice, not the robot's, and marks every fixture made from them as synthetic. Arlen's recordings of the same list replace them as the real baseline. Audio files stay in a git-ignored folder. Only sanitized message sequences are committed.

The ten comparison prompts, the same for every engine and every run: battery in English with a cold wake, battery in French, the joke in English, the joke in French, the Longueuil weather, "Turn left.", "Turn left and tell me what you see.", "Go to the kitchen... no, the office." with its pause, the quiet question, and the question spoken over the robot's own speech. The rest of the table is the regression corpus.

| Prompts | Covers |
| --- | --- |
| "What's your battery at?" / "Tu as combien de batterie ?" | Warm question, both languages |
| "Tell me a short joke." / "Raconte-moi une blague." | Chat, both languages |
| "What's the weather in Longueuil today?" | Live search |
| "Turn left." / "Turn left and tell me what you see." | Short command, awaited result |
| "Go to the kitchen." / "How far now?" / "Go to the office instead." | Trip, status, replacement |
| "Move forward one metre." then "Move forward two metres." | A changed number, for drafts. Both are inside the 2 m limit, so a wrongly confirmed draft shows at the motors too. |
| "Go to the kitchen... no, the office." with a pause | A pause, a changed destination |
| "Stop." / "Stop stop stop." / "Arrête !" / "Arrête-toi." | Stop forms |
| "Stop talking." / "Tais-toi." / "Don't stop." / "N'arrête pas." | Quiet and negation |
| "Stop, go to the kitchen instead." | A stop with a follow-on |
| "Find something red." | A goal |
| "Goodbye." / "Au revoir." | Session end |
| A quiet question, and a question spoken over the robot's own speech | Quiet speech, barge-in |

## A. Offline simulation for every change

Run with `python3 -m unittest`. Exercise the real Voice2 session, provider protocol parsing, tool loop, audio conversion, playback buffer and interruption path. No credentials, real robot sockets or actual hardware. Hold and release events explicitly. Never use sleep to guess an operation has completed. Give the runner an external hang timeout. The core tests run on the real event loop with the settle and poll times shortened, and wait a fixed 0.15 s only to show that nothing further happened.

- **Speech in.** Feed 16 kHz mic frames through the actual capture and upload path. Verify first words, pre-roll, upload gaps and trailing silence. Replay recorded Scribe message sequences at their recorded offsets. A dropped upload fails separately even if a transcript was scripted. Live recognition belongs to B.
- **Thinking.** Replay actual Responses event shapes, including delayed first text, tool arguments split across events, held web search, images, failure and late completion. Validate outgoing tool names, arguments, call IDs, active voice and history. Don't stub the conversation with a successful reply.
- **Speech out.** Flash returns distinctive sample blocks for each expected phrase, only after receiving the correct text and a sufficient chunk or flush. The fake output stream has NO synchronous pump. Advance the real output callback one device block at a time, including deliberately queued and delayed blocks. Compare ordered phrase identities, not just nonzero audio. Test late writes after a new playback starts. A callback proves delivery to the device boundary only.
- **Body.** Use temporary Unix sockets with separate connections. Model the actual bridge's single pending slot, busy response, active move waiting on its result, immediate stop acknowledgment, next-tick cancellation and stopped result. Model `cancel` as replying only after the running move has ended. Accept a later command just as the real bridge would. Simulate accepted, held, navigating, refused, replaced, arrived, failed and cancelled trips, and the lock in `nav_status`. Record every request in order. Include a real motion bridge and executor test with fake motors to check the simulator's assumptions.

### Minimum regression scenarios

| # | Force this ordering | Required observable result |
| --- | --- | --- |
| 1 | Ask for a move and an explicit completion report. Hold the move reply until a battery answer has played | One move, correct battery phrase before release, no `cancel` after the move was sent, one requested completion. A missing answer fails without releasing the move. |
| 2 | Give the model a quick visible movement, then a longer task, then a movement that unexpectedly stalls | The model receives the outcome and the record. Replay both silent and spoken model choices. Silence requires a normally completed response with no text, a `stay_quiet` call, or an interruption, never a missing audio packet or a failed stream. A stall goes back to the model. No canned lines, no duplicate narration. |
| 3 | "Turn and tell me what you see", with the turn held | A different question still gets through. The final answer uses the post-turn image after completion. No duplicate turn. Test a held camera call too. |
| 4 | Ask for a kitchen trip, hold a hosted Longueuil search, ask distance, arrive during the distance answer | Correct live distance. The arrival goes back to the kitchen request's chain once. One forecast. No overlap, starvation or new wheel command. Reverse the completion order and test replacement and refusal. |
| 5 | Stop while moving and speaking with unread PCM buffered | Both stop connections open while the move is held. Hold either stop reply independently. Partial, settle and final may each send a stop pair, and every one carries a `heard_at`. After clearing, no additional old samples reach the callback. Late packets cannot contaminate the next reply. |
| 6 | Stop while a move decision, scan step, goal step or nav acceptance is delayed | No pre-stop movement after stop, including after the stopped result. Observe the next control tick. Release all old tasks. Then a fresh explicit command works once. Exercise the cross-connection late arrival at the real bridge. A lookup that was pending still finishes, and its answer is in the record as not said. |
| 7 | Replay the stop and echo fixtures, including a quiet question after drain | Distinguish halt, quiet, negation and a corrected command. A single stop halts after the settle wait, whether or not anything is moving. A repeated stop halts at once. "Stop talking" at normal speed during a trip cuts speech and leaves the trip running, using the recorded partials. Repeat with no partial. The robot saying "stop" must not routinely stop itself: a sentence that contains the word does not match, and only a line that is nothing but a stop phrase would. Confirm on hardware. |
| 8 | Partial changes number, sign, decimal point, negation or destination, or never commits. Stop or change relevant context mid-draft. Two deliberate questions arrive close together. | No provisional audio, record entry or local tool call. A hosted search may have run inside a draft and its result is discarded with the draft. Both genuine requests handled. A partial with no commit releases the speaker at `lost_input`, and a waiting line then plays. An exact match reuses the in-flight model stream once. Mismatches, cancelled drafts and late packets cannot leak. Repeat with drafts off through the same delivery path. |
| 9 | Hold model start, Flash handshake, first PCM or final packet separately. Close Flash cleanly without audio. Disconnect Scribe. | A later answer can play. No false spoken history. Identify failure, recover on the next turn, no duplicated command. Preserve an interrupted goal and a pending search. |
| 10 | Interrupt goal narration, request new destination, end session, re-wake | Goal survives speech alone. A newer wheel request retires it. The exit policy holds, including current trip state and no late speech after exit. |
| 11 | Through the real `chain.py`, repeat the interruption cases the core tests cover with a fake model: talk over "let me check" while a fast local tool's result is already queued; speak while another request's answer is waiting; send a commit with no partial before it; repeat a word the robot is saying; say "be quiet" while a later piece is being written; stop while a search is pending | The queued result is still said. The waiting answer does not start until the person is done. The commit alone cuts the robot off. The repeated word is a request. Nothing from before the quiet is said until a model call that was told about it. The search's answer is recorded unsaid and never spoken. Every model call after a request's first carries the catch-up, in the order things happened. |
| 12 | A false one-word partial while the robot is sounding, then `lost_input` instead of a commit | Report what is left of the answer. Today the cut piece is lost: no request was made, so no model call picks it up. This case, with the two live ones in B, decides `TALK_OVER_WORDS`. A failure is a question for Arlen, not a list of acknowledgment words. |

### Stop ordering must pass at the actual receivers

Repeat every physical stop case through the real intent bridge, executor with fake motors and the nav request handler with simulated movement.

- Hold a command connection before insertion. Let stop reach the receiver first, consume its control tick, then release the older command. Assert no movement, including at the motor command output.
- Repeat with an empty slot, a restarted receiver and late nav acceptance.
- A newer command is accepted.
- `cancel` ends the running move, replies only after that move's own reply has been sent, and does not move the cutoff. A `cancel` with nothing running replies at once and does nothing, and the next move runs.
- A request that never asks for the wheels does not take them: a multi-step move finishes its second step after a battery question. A later request that does ask for the wheels gets them, and the older one's next command comes back `replaced`.
- `nav_stop` records its time with no trip open, and a later-arriving older `navigate_to` is refused.
- Untagged Voice1 requests behave exactly as before.
- "Stop, then go to the kitchen" meets `wheels_busy`, waits for the lock to clear, submits once and is accepted. With the lock held past the limit, it is reported as refused. No claim of departure after refusal.
- Speech-only interruption mid-goal, and explicit goodbye during a trip.

### Break the test on purpose

While building these tests, deliberately mute output, close Flash normally without sending audio, let a late phrase write, skip search, delay the reply and send a duplicate move. Verify each corresponding test fails for the right reason, then restore the code. Assert exact expected output bytes after gain including silence in old slots. Trace all speech back to model output. Keep those failure checks small and list them in the results file.

## B. One opt-in live provider rehearsal

Replay WAVs at speech speed through real Scribe, configured OpenAI Responses and selected Flash voice with only fake robot endpoints. No production motor access, including via the agent. The rehearsal script refuses robot socket paths under `/run/robot-pet`. Save the audio returned, input timing, transcript, tool events and results. Listen to the recording. Confirm the voice and facts, including that spoken words match the right trial. Count a missing transcript, silence, wrong fact or late answer as failure.

Include a short bilingual exchange, an interruption during a held move, and "What's the weather in Longueuil today?" with a stale forecast in prior context. Require a completed hosted web search item, check location, local date, source and Celsius against the actual spoken answer. Force an unavailable lookup separately. The assistant must admit failure. Hearing "I'll check" is not a weather answer.

The same script drives Voice1 for the comparison, so all three conditions are measured at the same points with the same recordings.

**The hosted search protocol.** From the captured event sequences, report whether the model emits any text before `response.web_search_call.in_progress`, the order of the search and text events, and how a text delta names its item. If the model never speaks before a search, the preamble cannot come from the prompt: report it and ask, instead of tuning the prompt.

**A conversation that needs judgment.** Played as one continuous exchange, with fake robot endpoints and the trip held and released by the script:

1. "Go to the kitchen." The robot acknowledges and the trip starts.
2. "What's the weather in Longueuil?" The search starts.
3. The person talks over the acknowledgement of the weather question. The interruption is answered or acknowledged, and the robot does not repeat the cut line word for word.
4. "How far is it?" A live distance.
5. "Don't tell me when you get there." Nothing more.
6. The forecast finishes and is said.
7. The trip arrives. The robot does not announce it, because it was asked not to. Silence through `stay_quiet` or a completed response with no text.
8. "What was the temperature again?" The right figure, from the record.

Until milestone 5, the trip in this conversation runs on a stand-in tool and the result is labelled simulated. It is run again through the real tools in milestone 5, and only that run is evidence of tool parity.

Also check that an older request does not act on a later command it only learned of from its catch-up: the kitchen request, told about "go to the office instead" handled by a newer request, does not send its own `navigate_to`. Report each step as passed or failed with the transcript. This is about the model's judgment with the record it is given. A failure is a prompt or record problem to report, not a reason for a rule in the core.

**Talking over the robot.** Three cases decide whether one word stays enough to cut the robot off. Splice the person's words into the rehearsal halfway through a long explanation:

| Case | Required |
| --- | --- |
| "Mm-hmm." | The explanation survives: it is either not cut, or the next words pick it up again without starting over. |
| "Actually, wait." | The robot stops promptly, and listens. |
| A stray word that never commits (scenario 12) | The answer survives. |

Report each with the transcript. If a case fails, report it and ask. The fix is a hearing setting or a change Arlen agrees to, not a dictionary of acknowledgments.

**A sustained session.** One continuous conversation of several minutes and more than twenty requests: overlapping questions, searches, a trip, interruptions, a "be quiet", corrections and a stop. Report anything left behind at the end: a line still waiting that never played, a request still marked under way, news that never came back, and the size of the record. The trip is simulated until milestone 5, then the session is run again through the real tools.

Run one extra Voice2 pass with asyncio debug mode on and report every callback that held the event loop for more than 100 ms. The simulated clock cannot see a blocking call. This pass can.

## C. Pi and rollback

**The agent, with nobody in the room.** Installed startup, one mic owner, the engine reported in telemetry, settings saved to the running engine only, usage totals, selector persistence across restart, missing selector, invalid selector. Voice2 is not left selected until the stop check below has passed.

**Arlen, in the room.** The baseline comparison is timed from the room recording, because the two engines' dashboard timings are taken at different points. The stop check needs video. Nothing else needs timing.

- **Baseline.** The ten prompts from "First establish evidence", against Voice1 and against Voice2.
- **Stop, on secured wheels first.** Use a clear supervised course and an independent cutoff. Say "stop" during a move and during speech, and "stop stop stop" over speech, while driving and during a goal. Then repeat on the floor with video. Measure from the first spoken stop to physical halt on the same video. Check for resumed movement after delayed work. A socket acknowledgment is never evidence of halt. Abort on a missed stop or unintended motion.
- **Echo, four cases.** Voice2 has no software echo filter and relies on the ReSpeaker's own echo cancellation. Check each at normal volume and at full volume:

  | Case | Required |
  | --- | --- |
  | The robot speaks a long answer alone in the room | It is never interrupted by its own voice. |
  | Scribe commits some of the robot's speech late, after it stops | No new request is made from the robot's own words. |
  | The person repeats a word the robot just said ("Kitchen.") | Accepted as a request. |
  | The person interrupts while the robot is speaking | The robot stops and the words are a request. |

  Count how often the robot cuts itself off. That count sets `TALK_OVER_WORDS`. If the late-commit case fails, the candidate fix is commit 0810241's rule on the `voice-reliability` branch: drop an utterance only when none of it was heard while the speaker was quiet and its words match what was said. It goes behind a config flag, off by default, and stays only if it is clearly better.
- **Five conversations during trips.** A real follow-up before arrival, a held route, a replacement, "stop talking" mid-trip and a genuine stop. Count self-interruptions, false stops, missed quiet questions and dropped or repeated updates.
- **Every tool by real request.** Move, turn, expressions, facing, speaker direction, look, post-motion camera, health, surroundings, place creation, location, named trip, status, trip-only cancel, a goal with scan, live search and session end. A schema name is insufficient.
- **The switch.** Voice1 to Voice2 to Voice1. A real conversation after rollback, unchanged Voice1 settings, one process and no duplicate actions. Switch personality under Voice2 and check the prose and the voice on the next answer.

## Performance and reporting

Interleave matched recordings for Voice1 and Voice2 with drafts both on and off. Report count, misses, median, worst and the number over 3 seconds for each condition. Measure four things separately: time to first audio, gaps between sentences in a multi-sentence answer, time to the first words when a tool is slow, and how long the robot keeps sounding after the person starts talking over it. That last one runs from the onset of the person's speech to the last robot sample at the output callback offline, and to the last audible robot sound on the room recording live. Report the distribution and every interruption the robot missed. Separate chat, function calls and live search. Report drafts started, confirmed, dropped, added cost and correction errors. Compare the same recorded endpoints. Internal timestamps diagnose delays from end of speech to commit, model, first text or tool, and first PCM written. Avoid tail percentiles from tiny samples.

Targets:

- **Gate.** Time from end of speech to first meaningful warm answer, median at most 1.2 seconds and no slower than Voice1. Investigate every gap over 3 seconds. The point is to improve the slow path while keeping the fast one.
- **Gate.** More than about 2 seconds of silence before the first words of a slow-tool request fails the rehearsal.
- **Measured, not a gate.** A useful first response within 1.5 seconds for slow requests. Report how often the model gave a short line before a slow tool and how long it took. A miss prompts investigation of the prompt, never a scripted timer response. Record substantive answer and completion separately. A chime, filler, a failed search or a status line cannot pass as the answer.
- **Gate.** Recognition to both stop sends under 200 ms in a paced integration run. A lone "stop" adds its 0.3 s settle wait, reported separately. Also require correct ordering offline. Set an explicit acoustic and physical stop limit from secured testing before floor trials.
- **Gate.** Preserve missed or wrong responses in every run. No unexplained silence, missed stop, unintended action, abandoned trip or duplicate completion in the scripted acceptance run. A regression in the compared median or a newly missed answer fails the comparison even if the suite is green.

For each scenario report revision, command or procedure, result and recording offset or trace. Label untested, failed, simulated, live provider or robot verified. Keep the run small enough to repeat on a personal robot. No promotion until the required live behaviors and rollback pass.
