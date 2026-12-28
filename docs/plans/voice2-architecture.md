# Voice2 architecture

**The core is written.** `src/voice2/conversation.py`, `speaker.py`, `wheels.py` and `words.py` exist, with their tests in `tests/test_voice2_core.py`. The code is a first draft of this document. When the two disagree, find out which one is wrong before changing either.

Baseline is Voice1 at 5739fae. Build order is in the [implementation plan](voice2-implementation.md). Tests and acceptance are in the [verification plan](voice2-verification.md).

## The idea

**The conversation is continuous. Requests are independent. Speech is interruptible. Work produces new information. The model decides what to do with that information.**

Almost everything below follows from that. When you are unsure what Voice2 should do, ask which reading of those five sentences fits, before you reach for a new mechanism. The robot gets smarter through what the model is told, not through code that guesses what the person meant.

## What the robot should do

Bloop acknowledges "Go to the kitchen" and starts driving. "What's the weather in Longueuil today?" starts a live search. While that search is pending, "How far now?" gets a fresh answer from the navigation bridge. The forecast and the arrival are still owed, and both are spoken when they are ready. Talking over the robot cuts off what it was saying, and the model hears that it was cut off. "Be quiet" ends speech and the trip carries on. So does "stop talking", unless Scribe sends "stop" on its own first. "Stop stop stop" halts the wheels.

## The details the idea does not settle

These are the few places where the idea alone would leave room for argument. They are settled.

1. **The loop never waits.** One loop reads what the person says. Every handler in it is a plain function. Anything slow is a task that comes back as an event.
2. **A stop word always halts**, without asking the model. The stop mark is set, a stop goes to both receivers, and everything being said ends. Requests heard before the stop stay silent for good.
3. **The wheels do one thing at a time.** Taking them ends whatever they were doing first. A request can take them only if it was heard after the last stop, and no later request has taken them.
4. **The speaker plays one line at a time**, in the order lines became ready, and never while the person is speaking.
5. **Nothing starts on a guess.** A request begins when the person's words are final.
6. **A request that nothing has come of yet takes the person's next words.** Until the model has said something for it or called a tool, the person was still talking: the words join the request, and the model is asked again with all of them.

There is no foreground or background request, no priority among lines, no table of outcomes, no queue of movements and no list of words that mean "carry on". Those ideas are gone, and nothing replaces them.

## Who is responsible for what

| Part | Responsible for |
| --- | --- |
| `Conversation` | What was heard, the record, requests and their catch-up, interruptions, quiet and halt. |
| `Speaker` | What is playing, what is waiting, synthesizing ahead, cutting speech off, and writing what the person heard into the record. |
| `Wheels` | Who has the wheels, replacing a move or trip, the stop mark, the lifetime of a move or trip, every send to a robot socket. |
| `chain.py` | OpenAI streaming and the tool protocol. |
| `tools.py` | What each tool does. |
| `scribe.py`, `flash.py` | Talking to the speech providers. |

Change things inside one part freely. Stop and ask Arlen before adding a new part, a new kind of request lifetime, or anything that makes one part reach into another's responsibility. That is where the tangle comes from.

## Decisions already made

Settled with Arlen. Do not reopen them while building.

| # | Question | Decision |
| --- | --- | --- |
| 1 | How does a new move replace a running one? | The motion bridge gets a `cancel` command. It ends the current move and does not count as a stop. Only a stop advances the stop cutoff. |
| 2 | A trip is refused with `wheels_busy` right after a move or a stop | The nav status reply exposes the lock. Voice2 waits for it to clear, for a few seconds at most, then submits the trip once. |
| 3 | When do drafts arrive? | **Dropped** on 2026-12-20. They were built and measured, and saved no time: Scribe's full wording usually arrives only 0.2 to 0.4 s before the commit. |
| 4 | What fills the silence before a slow tool? | The prompt asks the model for a short line in its own words. It is said as soon as it is ready. If the model skips it there is silence. The 1.5 s figure is measured and reported, never a gate. |
| 5 | Which tools does a draft get? | No longer applies: there are no drafts. |
| 6 | How strict is isolation from Voice1? | Voice2 may import a short list of leaf modules from `src/voice` and nothing else. Voice1 is not changed. |
| 7 | Two requests both want the wheels | The newest request that asks for the wheels gets them. An older request's wheel command is refused and its model is told `replaced`. A request that never asks for the wheels changes nothing. |
| 8 | Does a single "stop" halt the wheels? | **Changed.** A stop always halts, whether or not anything is moving. See "What got dumber". |
| 9 | What can the implementing agent touch? | The repo, the provider keys and the Pi. It never moves the wheels. |
| 10 | Pacing | **Changed.** Milestones 0 to 3 in order, one commit each on `voice2`, then stop for Arlen's go. A last milestone deletes Voice1 once Voice2 has passed. Voice1 stays the default until then. |
| 11 | What does the robot say after a stop? | Nothing. The model learns of the stop from the record on the next question. There are no scripted phrases anywhere in Voice2. |
| 12 | How much verification? | All offline scenarios and the live provider rehearsal. A lean in-room list. |
| 13 | Echo filtering in software | **None.** The ReSpeaker's own echo cancellation is trusted. Four echo cases are checked in the room. If one fails, a filter comes back behind a config flag, and only if it is clearly better. |

### Choices made while writing the plan and the core

These are the author's, not Arlen's. Arlen can veto any of them.

- **A lone "stop" halts at once.** Scribe often sends "stop" before "stop talking", so "stop talking" can also end a trip. Arlen accepted that on 2026-12-20. A 0.3 s wait was tried first: it was too short to tell the two apart, and it lost a real stop when the robot's own voice arrived during the wait.
- **Three loud words cut the robot off** (`TALK_OVER_WORDS`, and `TALK_OVER_RMS_MIN` in `scribe.py`). At one word, any little sound ended the whole answer. At two, at any loudness, the robot cut itself off with its own voice. Arlen chose Voice1's rule on 2026-12-21: three words, and a mic level that stayed above 150 for about a third of a second. While the robot is talking, fewer words don't cut it off, and quiet words are dropped as its own voice. The stop and quiet phrases act at once, however quiet. "Wait" is one of the quiet phrases: it ends the talking and leaves the wheels alone. A list of acknowledgment words is not the fix.
- **Usage is copied, not shared.** `voice.usage` imports `voice.elevenlabs_io`, which loads the whole Voice1 engine. Voice2 keeps its own copy of the cost code.
- **The stop check is a timestamp, not a counter.** Voice2 remembers when it last heard a stop and refuses any wheel command from a request heard at or before it. The receivers apply the same rule, so there is one rule in three places.
- **Nav gets a `nav_stop` command.** A stop records its time at the nav node even when no trip is running.
- **A halt ends wheel work only.** A lookup that is still running keeps running. What it finds is recorded and not said, because it was heard before the stop.
- **Ending a session is a halt, unless it went idle.** Goodbye, a dashboard end and a service stop all call the same `halt`. A session that ends because nobody spoke has nothing of its own moving, and a halt there would cancel a trip started from the dashboard.
- **Goodbye drops everything else.** Earlier requests are cancelled and stay silent. Only the goodbye itself is still said.
- **`stay_quiet` ends the model's turn.** It is how the model chooses silence, and the one tool whose result does not start another model call. Asked "what now?" after choosing silence, the model often ended the session: a plain "mm-hmm" could hang up. The result goes along with the chain's next model call, if news brings one. Arlen agreed to this on 2026-12-20.
- **Synthetic test speech.** The agent may generate test prompts with a stock ElevenLabs voice, not the robot's own. Arlen's recordings replace them as the real baseline.
- **The Pi runs the `voice2` branch during the work.** Redeploy pulls from git, so the branch is pushed to origin. Nothing is pushed to `main`.
- **Constructor arguments at three boundaries.** `Speaker` is given the audio device and the function that synthesizes a line. `Conversation` is given the function that runs a chain. `Wheels` is given the two socket paths. That is what lets the tests run the real core against a fake model, fake audio and fake sockets.
- **The record lives in one list shared by `Conversation` and `Speaker`.** The conversation writes what the person said and how work ended. The speaker writes what the person heard. One list keeps them in the order they happened.

## What got dumber, on purpose

Each of these was a special case in an earlier plan. The idea does not have them, and the robot is slightly worse for it. That is the trade.

- Two quick questions get two answers. Nothing joins or cancels them.
- Lines play in the order they became ready, so an arrival can be announced after a forecast.
- Each trip that ends by itself costs one small model call, even when the model then chooses silence.
- "Stop" with nothing moving still sets the stop mark. A move asked for a moment earlier that had not started is refused.
- Saying three words or more out loud while the robot talks cuts it off, whatever they are. The model sees what was cut and what was left unsaid, and picks up again ("…anyway, it's five degrees") or answers, or stays quiet. That costs a model call, about a second, before it carries on.
- A line that is cut off is recorded whole with `[cut off]`. Voice2 does not know which words were heard.
- A hosted search that is already running cannot take in a correction the person makes while it runs. The model sees the correction on its next call.
- One spoken stop can send the stop pair two or three times: on each partial and on the commit. Stops are harmless to repeat.

## The pieces

```
mic ──► scribe ──► events ──► Conversation ──► chain (one per request) ──► Speaker ──► ReSpeaker
                     ▲             │                 │
                     │             │                 └──► tools ──► Wheels ──► motion bridge, nav node
                     │             └──► halt ───────────────────────► Wheels (stop to both)
                     └──────────────── work_ended ◄───────────────────┘
```

| File | State | What it holds |
| --- | --- | --- |
| `src/voice2/conversation.py` | written | `Request`, `Conversation`. The loop, the record, catch-up, quiet, halt and goodbye. |
| `src/voice2/speaker.py` | written | `Speaker`, `Line`. The only code that writes to the ReSpeaker. |
| `src/voice2/wheels.py` | written | `Wheels`. The stop mark, who has the wheels, every send to a robot socket, the trip watcher. |
| `src/voice2/words.py` | written | The stop and quiet phrases, the talk-over word count. Pure functions. |
| `src/voice2/scribe.py` | written | Mic frames in, `partial`, `commit` and `lost_input` events out. Upload gate, pre-roll, reconnect. |
| `src/voice2/flash.py` | written | `synthesize(text)`: one Flash call, PCM chunks out. |
| `src/voice2/chain.py` | written | `think(request, model_input)`: the model stream and the tool loop. |
| `src/voice2/tools.py` | written | Tool schemas, snapshot readers and dispatch. Adapted from `voice/tools.py`. |
| `src/voice2/usage.py` | written | Cost totals. Copied from `voice/usage.py`. |
| `src/voice2/recording.py` | written | The last 10 minutes of conversation, in memory: mic audio, what was heard, what was said. For debugging. |
| `src/robot_voice2.py` | written | The service: config polling, command socket, wake loop, session start and end, telemetry, LEDs. |
| `src/robot_voice_start.py` | written | The launcher. Reads the selector and replaces itself with the chosen engine. |
| `src/config/voice_engine.py` | written | Reading and writing the selector file. |
| `src/config/voice2.py` | written | `Voice2Config`: provider settings, devices, personality. Same shape as `config/voice.py`. |
| `config/voice2_system_prompt.md` | written | Voice2's own prompt. Voice1's prompts are not edited. |

Three classes hold real concurrent state: `Conversation`, `Speaker` and `Wheels`. Everything else is plain functions. Timing constants live at the top of the module that uses them, each with a comment, not in the config file.

## How it runs

### The events

`Conversation.run` reads one queue. These five events are the whole interface to it.

| Event | From | What happens |
| --- | --- | --- |
| `("partial", text, heard_at)` | Scribe | The person is speaking, so nothing new starts playing. Judge the words for quiet, stop and talking over. |
| `("commit", text, heard_at)` | Scribe | Halt, quiet, or start a request. A commit that arrives with no partial before it still cuts the robot off. The words go in the record. The person is done speaking. |
| `("lost_input",)` | Scribe | The person is done speaking. Nothing is replayed. |
| `("work_ended", request, outcome, by_person)` | Wheels | Note the outcome in the record. Work that ended by itself goes back to its chain. Work the person ended is only recorded: its chain sees it when it next calls the model. |

`scribe.py` has two duties to the loop. It never sends an empty partial or commit. Every run of partials ends in a `commit` or a `lost_input`, on a timeout of its own if Scribe goes silent, so the speaker cannot be held forever. Scribe sometimes has the words and never commits them, so the last of the silence sent after speech asks it to.

### Judging words

`words.py` judges only what must act before any model call: a stop and a quiet. Everything else goes to the model. Text is lower-cased and punctuation is removed from the end of each word. Signs and decimal points stay, so "-2" is not "2".

| Question | Rule |
| --- | --- |
| Is it a stop? | With filler words removed ("Bloop", "please", "now", "s'il te plaît"), the whole utterance is a stop phrase, or stop words repeated. "Stop", "stop stop stop", "arrête-toi", "ne bouge plus". Not "can you stop by the kitchen". Not "don't stop". |
| Is it a quiet? | The whole utterance is a quiet phrase. "Be quiet", "stop talking", "tais-toi", "chut". |
| Is the person talking over the robot? | `TALK_OVER_WORDS` words or more, loud enough, while a line is playing. |

A final with more words than the stop ("stop, go to the kitchen instead") is an ordinary request, and taking the wheels for the kitchen ends whatever they were doing.

The model also has a `stop_moving` tool for phrasing the table misses. It calls `wheels.halt(request.heard_at)`, so it stops the wheels and leaves speech alone: talking over the robot has already ended what it was saying. When this tool ended speech as well, the model used it after an interruption and silenced its own new answer (heard twice on 2026-12-21).

There is no echo filter. The ReSpeaker cancels the robot's own voice in hardware, as it does for Voice1, where the software echo check has always been switched off. If the robot hears itself in the room, see the in-room echo cases in the verification plan.

### The record

`Conversation.record` is one list of short lines, oldest first:

```
Person: Go to the kitchen.
You: On my way.
Person: What's the weather in Longueuil?
You: Let me check. [cut off]
You (not said aloud): It should take a minute.
[trip {"target": "kitchen", "state": "arrived"}, for “Go to the kitchen.”]
```

The person's words go in when they are committed. After a stop comes `[you stopped]` and after a quiet `[you went quiet]`: the code has already carried it out, and without that note the model sometimes stopped again on the next request and lost it. A line goes in when it finishes playing, is cut off, fails, or is left unsaid. Work that ends goes in when the wheels say so. Nothing else writes to it.

The record and the list of requests last as long as the conversation, which is one run of the voice service. They are short and simply kept. Only the last forty entries go into a new request.

Each request remembers how much of the record its chain has been told (`seen`). Two places use `seen`:

- **A new request** is given the recent record, and its own words (`Conversation.input_for`). Something asked earlier that is still being done is shown in its place as a note saying another request is doing it, not as the person's turn. As a turn nobody had answered, "move forward" was done again by whatever was asked during the move. What the person said and what they heard are given as real user and assistant turns, and everything else as system notes. As one block of notes, an old "Be quiet" was read as a standing order.
- **Both** are also told what other requests are saying or have ready to say (`Conversation.about_to_say`, straight from the speaker's lines). A chain is often done several seconds before its answer has been heard, and the record only has what was heard. Without this, "Hang on a second" gave the forecast again while the first one was waiting to play.
- **Every later model call of a request** first calls `Conversation.catch_up(request)`, which returns what happened since that chain was last told, as context and not as instructions: "While you were working, this happened. Anything asked here is being handled by its own request: use it only to decide what you say." Words that began another request are given as a note saying so. As plain "Person: What's your battery at?", a move that came back answered the battery question a second time, 24 times of 24. A tool result, a trip arriving and a hosted search finishing all go through it.

That is how an older request learns it was cut off, that the person asked to be quiet, or that the person already asked something else, without acting on what a newer request is handling.

### Pieces of speech

A request's speech comes in pieces. Its first model call is piece 0. `catch_up` starts a new piece, and `chain.py` starts one when a hosted search finishes part-way through a call. Each line remembers the piece it belongs to.

`Speaker.hush(request, speaks_from)` leaves unsaid every piece of a request before `speaks_from`: it cuts the playing line if that line is in one of them, and moves waiting lines from them to the record as unsaid. Its task and its work carry on.

| What happened | What is left unsaid |
| --- | --- |
| The person talks over a line | The piece that line is in, and the waiting lines of that piece. Later pieces still play: a result that was queued behind an interrupted "let me check" is still said. |
| "Be quiet" | Everything the requests have said or will say, until each one's next model call. That call has been told about the quiet, so the model decides whether to speak. |
| A stop | The same, but requests heard before the stop never speak again. |
| Goodbye | Everything from every other request, for good. |

### The chain

`chain.py` is one function, `think(request, model_input)`, about seventy lines. The session hands it `run_tool`, which is `tools.run` with the session's own parts filled in. It is protocol and holds no state of its own.

```
think(request, model_input):
    loop:
        stream a response:  model, instructions = prompt + personality + date, time and place,
                            previous_response_id = request.chain_id, input = model_input,
                            tools, reasoning effort none (low once start_job was called)
        each finished sentence of text      ->  speaker.say(request, sentence)
        a hosted search finished            ->  request.piece += 1
        each function call                  ->  kept for after the stream
        response completed                  ->  request.chain_id = its id
        no function calls were kept         ->  return
        results = await each kept call, from tools.py, run in order
        any pictures the tools took         ->  one more user turn after the results
        model_input = conversation.catch_up(request) + results
```

**Jobs.** Conversation gets no thinking, so it's quick. When a request will take several rounds of looking, deciding and acting, the model calls `start_job` with its opening words. They are spoken at once, and every later model call of that request has reasoning effort low. It's the same chain with the same tools and limits. Other tool calls need no words.

**Limits.** One request may use tools for `max_steps` rounds (60 by default) and work for `max_minutes` (7 by default), both in the Config window. A change reaches the next answer without starting voice again. When either is used up, the model gets one last call with `tool_choice` none and a note that it can start nothing more, so it says in its own words how far it got. The limits are looked at between model calls, so a move or an answer under way is finished first. Steps count for the whole request. The clock starts again when the news of a trip's end comes back, so a long drive doesn't use it up.

Two things matter here. The loop ends when a response asks for no function calls: catch-up alone never starts another model call, or the model would answer its own words. And catch-up is taken after the tool results are in, right before the next call, so it includes everything said while the tool ran.

Milestone 0 confirms the order of the hosted search events: whether text arrives before `response.web_search_call.in_progress`, and how `response.output_text.delta` names its item. If the model does not say anything before a hosted search, the fix is in how the search is called, not in tuning the prompt.

A provider failure is caught here and logged. In the record, `[model failed: …]` takes the place of the person's words, found by `request.place`. Nothing is said. The next request works. Left in the record as a question nobody had answered, a failed question was answered by the next request instead of its own.

The instructions end with the request's own words, at every call, so a chain still knows which request is its own after newer ones have arrived.

### Work coming back

A move is awaited inside the tool call that asked for it. Its reply is the tool result, and the chain goes on from there. That is "back to the chain that started it" with no machinery.

A trip outlives its tool call. `Wheels` watches it and posts `work_ended` when it arrives, fails or is lost. A few unanswered status checks in a row are forgiven; after five it says that nobody knows how the trip is going. A trip is accepted before the nav node has looked at whether it can leave, so `start_trip` waits up to a second for that, and the model hears the real reason if there is one. If the person is speaking, the news waits until they finish, so the model hears what they said first ("don't tell me when you get there"). The wheels do not wait for anything. `Conversation.report` then waits for the request's earlier model call to finish, and gives the chain its catch-up and one message: what ended and how, tell the person in a few words, or call `stay_quiet` if they asked not to be told. Asked to judge whether the person "would want to know", the model kept every arrival to itself.

When a trip is accepted, the record says it is under way. The command itself stays the person's turn, since it has had its answer.

When the person ended the work, with a stop or by asking for something else, `Wheels` posts `work_ended` with `by_person` set. The outcome goes in the record and no model call is made.

**Goals come after the stop point.** The sketch: a goal is a tool that runs its loop inside the request's own task and takes the wheels one step at a time, so a newer request or a stop ends it through the wheels with nothing new in the core.

**From one session to the next.** The service keeps the record in memory. A wake within 10 minutes of the last session's end carries on with it, after a line saying that the robot was asleep and nothing asked before is still being done. After that, or after a restart, it starts empty. What a chain saw, such as pictures, isn't in the record.

### Tools that touch the wheels

Every tool that moves goes through `Wheels.take`. The tools are the base actions, and the model puts them together: there is no tool for facing the person or for looking all the way around, which are `inspect_speaker_direction` then `turn`, and a few looks with the head turned. The prompt and the descriptions say what each tool does, not when to put which together. A few need a note:

- **`cancel_navigation`** ends the current trip without a stop. It goes through `Wheels.cancel`, which releases the wheels as a take does and sends both cancels, so the trip watcher and the owner of the wheels stay right. It counts as a take: an earlier request the model is still deciding on can't start its trip afterwards. It sets no stop mark.
- **`drive`** is the wheels driven freely: a list of steps, each a forward speed and a turn rate held for some seconds, sent to robot-motion as one `drive` intent so the steps follow each other without a pause. It is a take like `move`, so it ends a trip. robot-motion holds its speeds to 0.4 m/s and 120 degrees a second and the whole drive to 10 seconds, waits for the lidar's scans when a step goes forward or back, and ends the drive with `safety_blocked` when the safety gate blocks the way it is going. The gate knows the map's barriers only while the nav node knows the robot's place, so the result's `map_known` says whether it did. There is no `dance` any more: a wiggle is a drive of two steps.
- **`navigate_to`** takes a saved place's name or a point on the map (`x`, `y`, and a heading if wanted), which the nav node has always accepted. `where_am_i` gives the robot's own position and every saved place's, so the model can work a point out from them.

### Tools that touch the face

The eyes and the head each have a service of their own, with a socket: `docs/eyes.md` and `docs/head.md`.

- **`set_expression`** sends one of the eyes' names to `robot-eyes` and waits for its answer, which is the tool's result. It sends the same name to `robot-head` without waiting, since the head's part is only for show. It never touches the wheels. With a number of seconds, both go back to neutral by themselves when those are up: the eyes' service and the head's each keep that time, so it holds after the session is over.
- **`look`** takes nothing and moves nothing. It takes one picture from the camera, wherever the head points, which it reads from the head's telemetry. To see somewhere else the model calls `move_head` first. The ruler and corridor lines are drawn for a camera that looks straight ahead, so a picture taken more than 5 degrees off goes without them, and its caption says where the head points and which `turn` would face it. So does one taken when the head refused or its servos didn't answer. On a robot with no `robot-head`, every picture is marked as before.
- **`move_head`** takes two angles and a roll for the head, and takes no picture. It asks `robot-head` to point there and waits the time the reply gives. It is how the model moves its head for its own sake: to face something, or to tip it to one side. It can say for how many seconds the head stays there. With null for both angles it only rolls the head, which goes on following whoever is talking.
- **`move_eyes`** sends the eyes' own `look` command, so the eyes turn without the head. **`wait`** sleeps, for at most a minute, so that what is called after it in the same reply comes later.
- **`look`** gives, with its picture, each face the detector found as degrees left and up from the middle of the picture, worked out from the lens's 86 degrees across, and where the head points, from the head's telemetry. These came with `check_surroundings` at first, a tool for "what is around the robot", and asked "do you see me?" the model called that, read an empty list of faces and said nobody was there, without a picture. So what the camera gives is all in `look`, and the distances have a tool named for them.
- **`check_distances`** gives the distance sensors' readings and the lidar's last scan as the nearest thing in each of twelve directions, which `robot-lidar-status` works out twice a second (`control.safety_gate.scan_sectors`) and sends with the lidar's telemetry. The lidar only scans while something wants the wheels, so most of the time there is no scan to give.
- **`set_timer`** and **`cancel_timer`** keep timers in the voice service (`RobotVoice2Service.timers`), not in the session, so a timer can go off after the session it was set in. Every model call has the running timers in its instructions. One that goes off reaches the conversation as a `timer` event, which begins a request of its own with the timer's note as its news. With no session under way, a timer going off starts one, as the dashboard's talk now does, without the wake chime. Timers are not saved: a restart of the voice service loses them.
- **`move` and `turn`** leave the head alone while the wheels move. For the picture taken afterwards they ask it to look straight ahead for four seconds, because the picture's marks are drawn for a camera that looks straight ahead. Then the head goes back to whoever is talking.

### The head follows whoever is talking

No tool does this, and the model takes no part in it. For as long as a session lasts, `gaze.follow_speaker` runs beside the conversation (`src/voice2/gaze.py`), unless `follow_speaker` is off in the config.

- **The mic says which way.** The service's `DoATracker` already keeps the last direction a voice held for half a second. The loop takes a direction only when Scribe heard words within two seconds of it, because the mic board's own speech flag also passes other sounds. The mic gives no height, so the head tilts up 30 degrees, then tries 55.
- **The camera says where the face is.** The voice telemetry carries `faces_wanted` while a session follows, and `robot-vision` detects while that is true even with its own switch off, without changing the switch. A face's place in the picture and where the head pointed for that picture give the face's direction from the robot's front. A picture counts only if it was taken after the head came to rest. One less than 8 degrees off moves nothing.
- **A face it sees wins over the mic.** The mic is fooled by other sound, so once the camera has a face the head keeps to it. Of two faces in a picture it takes the one within 30 degrees of the voice, or else the one nearer where it looks. The mic moves the head again only after two pictures in a row without a face, taken while the head looked where the face should be. With no face and no voice from elsewhere, the head stays where it is.
- **The body may turn under it.** Each time around, the loop reads the IMU's yaw and moves the direction it follows by as much as the body turned, the other way. So the head stays on the person through a `turn`, up to its 120 degrees to either side, and is about a second behind.
- **`robot-head` does the pointing.** Once a second the loop sends `{"follow": [left, up]}`. A look that names a direction takes the head for its seconds, or for six, and the gamepad takes it for as long as it steers. An expression only leans the head from wherever it follows (see "Following" in `docs/head.md`). When the session ends the loop sends `{"follow": null}` and the head goes straight and level.
- **What it does not do yet.** A second person talking from outside the picture does not turn the head while it sees a face. The mic sits on the robot's left side, which puts its direction a few degrees off for somebody near. Driving forward or back moves nothing: the camera corrects it once the face has moved in the picture. Which way the IMU's yaw counts has not been checked on the robot.

The model may call several tools in one response. The chain runs them one after the other, in the order they were called, and sends all the results back together.

### Tools that keep things in mind

- **`update_todos`** replaces the to-do list, which belongs to the conversation (`Conversation.todos`). Tasks are done in sequence. Every model call has the list in its instructions, so a new request can add "go to the kitchen" behind a trip that another request started. When a trip ends, `Conversation.report` tells the request that started it to carry on with the next pending task, whoever asked for it. If nothing is under way when the list is written, the tool's result says to begin now. A stop drops the list, and a request heard before the stop can't bring it back. A list with every task done is emptied. It ends with the session.
- **`add_note`** and **`remove_note`** keep notes from one conversation to the next, in `/home/pi/.config/robot-pet/voice2-notes.txt`, one note to a line. Every model call has the notes at the end of its instructions, so there is no tool to read them. The file holds 2000 characters; past that, the model is told to remove a note first. A note is removed by its exact words. To forget something yourself, delete its line, or the file.

## Wheels

`Wheels.take(request, tool, **parameters)` is the only way to move. In order:

1. Under the lock: refuse with `stopped` if the request was heard at or before the stop mark. Refuse with `replaced` if a later request has taken the wheels.
2. Record the take. End what the wheels were doing: send `cancel` to the motion bridge and `nav_cancel` to the nav node, and once they confirm, retire the trip watcher and post `work_ended` for the old request. Both are always sent, whatever was running. A cancel with nothing to cancel does nothing. If the motion service doesn't confirm its cancel, or the nav node doesn't confirm it while one of our trips is being followed, the new work is not sent and the model is told. The old work keeps its owner and its watcher, because it may still be going. `cancel_navigation` works the same way.
3. A trip: wait for `nav_lock` to clear, up to 5 seconds, then send `navigate_to` once. If it is accepted, start the watcher. Whatever comes back is the tool result.
4. A move: send it, release the lock, and wait for its reply outside the lock so a newer request can take the wheels mid-move.

`Wheels.halt(heard_at)` is a plain function. It sets the stop mark, retires the watcher, posts `work_ended` for the request that had the wheels, and starts `stop` and `nav_stop` on two separate connections, both carrying `heard_at`. It does not wait for either.

A stop that lands in the middle of a take is caught by the receivers: every move and trip carries its request's `heard_at`, and both receivers refuse anything heard at or before their own stop mark.

Socket trouble never raises. A missing socket, a timeout or a reply that is not JSON comes back as `{"ok": false, "error": "no_reply"}`, and the model says what it knows. There is no retry and no queue of movements.

## Speech

`Speaker.say(request, text)` adds a line. `play_next` starts the oldest line, unless a line is playing or the person is speaking. `play` writes the line to the device as its audio arrives, waits for it to finish, and writes it to the record. Then the next line starts.

- Nothing reserves the speaker. Thinking, searching and waiting on a tool hold nothing.
- The playing line and the next line waiting are synthesized at once. The playing line streams. Only the line ahead is buffered, so the next line is usually ready the moment the current one ends. A read-ahead is cancelled when its piece is hushed.
- A playing line is never cut for another line. Only `hush` cuts.
- The person is speaking from their first partial until the commit or `lost_input`. Nothing starts in that time. Lines that were ready wait and play afterwards.
- A line is playing from when it is picked until it ends, but it is only *sounding* once its first audio has gone to the device. If the person starts speaking before then, the line goes back to the front of the queue, keeps its audio coming, and plays when they finish. Only a line that is sounding can be cut off. A slow voice provider never costs the person an answer.
- A line that cannot be synthesized or played is logged and recorded as failed. It is not retried and not replaced by a canned phrase. The next line plays.

`flash.py` must treat a Flash call that ends with no audio as a failure and raise, so the speaker records it.

## Receiver changes

These are the only changes to the services that move the robot. Each one leaves untagged requests, which is everything Voice1 and the dashboard send today, behaving exactly as before.

**Motion bridge, `src/control/motion_intent.py`.**

- A request may carry `"heard_at"`, a finite number. Anything else in that field is rejected as `invalid_heard_at`, except on a `stop`: a stop always stops, and one with a bad `heard_at` counts from the bridge's clock.
- The bridge keeps `_latest_stop_at`. It starts at the bridge's own start time, so a request that predates a restarted receiver is refused.
- `stop` sets the stop flag and, under the same lock, raises `_latest_stop_at` to the stop's `heard_at`, or to the bridge's clock for an untagged stop. This happens even when nothing is moving.
- A tagged command whose `heard_at` is at or before `_latest_stop_at` is refused with `{"ok": false, "error": "stopped"}`. The check runs under the existing lock, before the pending slot is filled, and again when the pending entry is taken.
- On the stop's tick, the waiting request is thrown away as before, unless it is tagged as heard after the stop. "Stop. Turn left." can put the turn in the slot before the motion service has got to the stop, and the turn was asked for afterwards.
- A new `cancel` command ends the running move, and a move still waiting to start, with the error `cancelled`. If the motor loop doesn't confirm it in time, it replies `cancel_timed_out`, never `cancelled`. **It replies only after that move has ended and its own reply has been sent**, and at once when nothing is running. It does not touch `_latest_stop_at`. `Wheels.take` relies on this: it sends the replacement as soon as `cancel` replies.
- The bridge takes a `clock` argument defaulting to `time.monotonic`, as the motion service already does.

**Motion service, `src/robot_motion.py`.** Service `cancel` requests next to stop requests each cycle.

**Nav node, `src/ros_nodes/nav_node.py`.**

- `status()` adds `"nav_lock"`.
- The node keeps `latest_stop_at`, starting at its own start time.
- A new `nav_stop` command with `heard_at` cancels any trip with the reason `stopped` and raises `latest_stop_at`, under `trip_lock`, whether or not a trip is open. Like the bridge's stop, it always stops; a bad or missing `heard_at` counts from now.
- A `navigate_to` with a `heard_at` that is not a finite number is refused as `invalid_heard_at`.
- A `navigate_to` carrying a `heard_at` at or before `latest_stop_at` is refused with `{"ok": true, "accepted": false, "reason": "stopped"}`, under `trip_lock`, before a trip is created.

Both processes run on the same Pi and read the same monotonic clock, so no clock synchronization is involved.

**Other shared files touched.** None of these changes what Voice1 does.

| File | Change |
| --- | --- |
| `src/telemetry/messages.py` | `voice_update` gains `engine`, defaulting to `"voice1"`. |
| `src/robot_web_dashboard.py` and its static files | Show the running engine, switch engines, edit the running engine's settings. |
| `systemd/robot-voice.service` | Starts the launcher. |
| `pyproject.toml`, `scripts/redeploy-robot.sh` | Know about the `voice2` package, the new modules and the prompt file. |

`src/drivers/respeaker.py` is not changed.

## What stays the same

**The pipeline.** ElevenLabs Scribe v2 realtime hears. The configured OpenAI text model thinks, through Responses streaming with tools. ElevenLabs Flash v2.5 speaks in the selected personality's voice. Scribe is told to expect English: left to guess, it turned short phrases from across the room into other languages. French is an afterthought, and is not expected to be heard well. No OpenAI audio. No generic fallback voice.

**Listening.** One mic path drains continuously during a session. Wake is detected locally. Pre-roll is kept through the chime and Scribe opens on wake. Uploads are gated locally and the connection stays warm between turns. Carry over Voice1's Scribe settings and constants unchanged as the starting point.

**One service, two engines.** `robot-voice.service` keeps its name. The launcher reads a selector file and starts one engine. The default is Voice1. A missing or invalid selector means Voice1. Switching stops one process before the other starts. There is no live handoff.

**Voice1 is untouched** until the last milestone deletes it. No file under `src/voice`, no `src/robot_voice.py`, none of Voice1's prompts and none of Voice1's tests change. This is checked by a test and a diff.

**What Voice2 may import.**

| Allowed | Why |
| --- | --- |
| `drivers.*`, `telemetry.*`, `config.*`, `lib.*`, `control.motion_intent`, `robot_nav` | Hardware drivers, wire formats and protocols shared by the whole robot. |
| `voice.wakeword`, `voice.personality`, `voice.doa`, `voice.camera_overlay`, `voice.model_frames` | Leaf modules with no link to Voice1's turn machinery. |

Everything else under `src/voice`, and `robot_voice`, is off limits. A test reads Voice2's source for imports outside this list, then imports Voice2 and checks that `voice.assistant`, `voice.tools`, `voice.elevenlabs_io`, `voice.agent_runner` and `voice.session` are absent from `sys.modules`.

**The cost of isolation.** Voice2 takes a one-time source copy of what is trapped inside Voice1: the tool definitions and snapshot readers, the Scribe and Flash protocol details, the usage totals and the service shell's wake handling. Keep the working algorithms. Drop every dependency on the old turn machinery.

## Engine selection, settings and dashboard

**Selector.** `/home/pi/.config/robot-pet/voice-engine` holds one word, `voice1` or `voice2`. The systemd unit starts `robot_voice_start.py`, which reads it and replaces itself with `robot_voice.py` or `robot_voice2.py`, passing its arguments through. Missing or invalid means Voice1, with a log line saying why.

**What is running.** `voice_update` gains an `engine` field that defaults to `"voice1"`. Voice2 passes `"voice2"`. The dashboard shows the engine from telemetry, which is the running process speaking for itself.

**Switching.** The dashboard writes the selector and restarts `robot-voice.service`. Voice2 halts on the way down. Voice1 leaves an open trip running when its service stops, as it does today.

**Settings.** Voice2 has its own file, `/home/pi/.config/robot-pet/voice2.json`, seeded on first start from `voice.json`: devices, gains, wake settings, chimes, personality, voice and model. Voice1's file is never written by Voice2. The capture channel is not taken from Voice1. Voice2 listens to channel 0, the mic board's most echo-cancelled one: on Bloop, channel 1 let enough of the robot's voice through for Scribe to make sentences of it, and channel 0 let through almost none. The dashboard shows and saves the settings of the engine that is running.

**Mic board gain.** `mic_board_gain` (30 by default, in the Config window) is set on the mic board every time Voice2 starts listening. It amplifies the mics before the board's echo cancellation; `input_gain` multiplies what comes out after it. On 2026-12-21, with Arlen talking over the robot from across the room, none of their voice came through at the board's own default of 10, some did at 20, and about twice as much at 30. The robot's voice alone stayed well under the talk-over level at all three. Room noise rises with the gain, so the level that starts an upload to Scribe scales with it. The wake gate is its own setting: 250 suits a gain of 30.

**Recording.** With "Record conversations" on (it is off by default), the service keeps the last 10 minutes of conversation in memory: the mic audio as Voice2 heard it, Scribe's words, when the robot was talking and what was cut off. Waiting for the wake word is not recorded. This recording is not written on the robot, and a restart wipes it. `scripts/grab_voice_recording.py` copies it to `data/voice-recordings`, so bad behaviour can become a test. Clips are committed only with Arlen's yes.

**Wake clips.** Every wake word detection writes the 2 s of mic audio up to it to `/home/pi/.config/robot-pet/wake-clips`, whatever the "Record conversations" switch says, to learn what wakes the robot by mistake. The file name is the time, the wake score, the speech score and the verdict. A wake whose speech score is under 0.5, such as music, is `rejected`: it is saved, but the robot stays asleep. They are kept until someone deletes them, at about 64 KB each. Fetch them with `rsync -a pi@robot-pi.local:.config/robot-pet/wake-clips/ data/wake-clips/`.

**Sessions.** A session does not go idle while any request is still under way.

**Telemetry.** Voice2 publishes the same `voice_update` wire format. The core logs every event it handles. The service adds timeline marks for latency: partial, commit, first model text, first PCM written, stop recognized, each stop send written.

## When things fail

| Failure | Behavior |
| --- | --- |
| Model stream errors or stalls | Recorded as `[model failed: …]`, in place of the question. Nothing is spoken. The next request works. |
| Flash closes with no audio, or stalls | Recorded as `[speech failed]`. The next line plays. |
| Scribe disconnects | Reconnect as Voice1 does. Send `lost_input`. Never replay. |
| Motion or nav socket missing, refused or timed out | The tool result is `no_reply`. The model says what it knows. No retry. |
| A move or turn fails | The result goes back to the model with a hint where one helps. The prompt asks it to stop, say what happened and what it is trying to do, then try again only if it thinks that can work, and otherwise ask. No code enforces this. |
| A trip is refused | The tool result says so. Never described as a departure. |
| A trip's status disappears | Five unanswered checks in a row end the watch, and its chain is told that nobody knows whether the trip is still going. |
| Hosted search did not run or failed | The prompt requires the model to say the lookup failed, never to answer current conditions from memory. |
| The model is unavailable | The log and dashboard show the fault. There is no spoken fallback. |

A socket acknowledgment is never evidence that the wheels stopped.

## Walkthrough

This is `WalkthroughTest` in `tests/test_voice2_core.py`, in words.

1. "Go to the kitchen." The request starts a chain. The model says "On my way." and asks for the trip. `Wheels.take` sends `cancel`, `nav_cancel` and `navigate_to`. The nav node accepts. The watcher starts.
2. "What's the weather in Longueuil today?" A second request starts a chain of its own. Its input shows the record so far and the kitchen request still under way. The search begins. Nothing waits for it.
3. "How far now?" A third request starts. Its input shows both earlier requests still under way. It reads navigation status and says "About three metres."
4. The search returns. "Five degrees and snowing." is a ready line and plays when the speaker is free.
5. The trip arrives. The watcher posts `work_ended`. The kitchen request's chain is caught up on everything since "On my way.", in order, gets the news, and says "I'm in the kitchen." after the forecast.

Had the person said "stop moving" during step 3: the stop mark is set, `stop` and `nav_stop` go out, everything being said ends, the trip is recorded as stopped by the person and no chain is told. The forecast, when it arrives, goes to the record unsaid, because its request was heard before the stop.

Had the person talked over "On my way." with "how long will it take?": the line is cut off, the trip carries on, and the question is a new request whose input shows "You: On my way. [cut off]".

## Latency

Compare Voice1 and Voice2, from the first end-to-end milestone, on the same recordings. Do not promote a slower version. Three numbers are measured separately: time to first audio, gaps between sentences, and time to the first words when a tool is slow. The targets and how they are measured are in the verification plan.

The first line is said when its first sentence is complete and Flash has returned its first audio. Synthesizing ahead shortens gaps between sentences. If answers feel slow in the room, try a shorter end-of-speech pause first: it is a setting.

## Left out on purpose

- Live handoff between engines.
- Shared code moved out of Voice1.
- A queue of pending movements.
- Retries for provider calls or wheel commands.
- Scripted speech of any kind, including after a stop and during provider failure.
- Knowing which words of a cut line were heard.
- A software echo filter, unless the in-room echo cases ask for one.
- Lists of words that mean "carry on" or "I'm interrupting". The model reads the words.
