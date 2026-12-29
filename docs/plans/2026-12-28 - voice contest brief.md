# Voice contest brief

You are one of two agents each building a new voice engine for Bloop, a small robot pet. One builds Voice3, the other Voice4; you were told which is yours. You work alone, without Arlen in the room, until you hand in. At the end both engines are evaluated on scenes neither of you has seen, Arlen listens to both, and the better one replaces Voice2 on the robot.

Read this whole brief first. Then read `CLAUDE.md`, which governs every line of code you write.

## What we want

**Talking to Bloop should feel like talking to, and working with, a person.** That sentence is the test for every judgment call you make. When a rule below and that feeling disagree, the feeling wins, and you write down that you chose it.

In Arlen's words: "an agent that is capable of walking and talking at the same time, naturally, just like a human. I should be able to give it a nav task and then chat and then ask about the weather. It should respond naturally to barge in and interruptions, it should respond the way a human would to a 'why?' interruption mid-response."

There are no target numbers. Closer to zero is better on every wait.

### In conversation

- It walks and talks at once. A trip, a chat and a weather question can all be under way, and none waits for another.
- It never leaves you hanging. Words come first and fast. A long action needs only a few words at its start, not a running commentary.
- It says each thing once.
- An interruption is handled as a person would handle it. "Why?" in the middle of an answer gets answered. A short "okay" or "mm-hmm" does not throw the answer away.
- Only what was said aloud counts. A sentence the person never heard is dropped, and the model is never told it was said.
- It tells the truth about what it did, including a trip that failed or a move that never started.
- It ends when asked, promptly, with a goodbye.
- It keeps working over a long session. An hour of talk, trips and tool use should feel the same at the end as at the start: as quick, as accurate, and still remembering what was said early on.

### Hearing

- It does not answer speech that plainly isn't meant for it. Judge from the words and how loud they are. Telling voices apart is out of scope.
- Room noise neither starts a reply nor holds one back.
- A stutter or a fragment ("S-", "Uh- And-") is not a request.

### Doing

- Tools are general and can be combined. No shortcut tool that exists to make one request fast.
- Several tools can run from one reply, at the same time where that makes sense.
- There is room for more abilities later without everything getting slower.
- Steps that follow from each other are carried through across sentences ("go to the kitchen, then dance"). A step that depends on a failed one does not run.
- Replies are quick in conversation. Thinking is for acting. The limit on steps and time for one piece of work stays settable from the dashboard.
- It remembers the conversation, its notes, its to-do list and its timers.

### Body

- It uses its expressions well: eyes and head. They are a large part of what makes it feel alive. Expressions go back to neutral.
- It faces the person from "Hey Bloop" on. Other uses of the head win while they last, and then it looks back.

## What is wrong today

Voice2 is the engine on the robot now. Everything else on the robot works well; voice is the janky part. The problems Arlen named:

1. It answers anyone. Cross talk in the room becomes a request.
2. It repeats itself.
3. Requests and their replies overlap, with poor coordination between them.
4. Tool calls are slow and run one after another.
5. Room noise causes trouble: it holds replies back and loses words.

Where to see them:

- `docs/plans/voice2-results.md`: what was measured, and what was tried and dropped.
- `data/voice-recordings/`: real sessions, each a WAV and a JSON of what happened when. The two from 28 December (`213345`, `213925`) show most of the list above in under two minutes.
- `data/voice2-rehearsal/`: earlier rehearsal runs with their events and summaries.

Things we have seen and believe. Check any you plan to lean on:

- Luna ignores a prompt rule that says "words first". With that rule in place it still opened with a tool call, and the person waited 9 s.
- A tool call that comes after a spoken sentence sends the model round again, and it often says the sentence a second time.
- An expression tool call made before any words has cost 8 s of silence.
- OpenAI's hosted web search takes 5 to 8 s and the reply is tied up until it returns.
- Scribe sends partial words about once a second and ends a turn after 0.6 to 0.7 s of silence.
- Latency swings from hour to hour. One fast run proves nothing.
- On the robot, some of its own voice leaks back into the mic, and Scribe follows the louder voice. When the person talks over the robot, their words can be missing from the commit and show up only in a partial, or not at all (`docs/plans/voice2-results.md`, "Talking over the robot"). The rehearsal room has no such leak, so a design that only works when Scribe hears the person cleanly over the robot will rehearse well and fail on the robot.

## What is fixed

- **Speech to text is ElevenLabs Scribe v2 realtime. The model is `gpt-6-luna` through OpenAI. The voice is ElevenLabs Flash v2.5.** No other provider, no other model, no OpenAI audio.
- The robot's other services and their sockets: motion, nav, head, eyes, vision, telemetry.
- The wake word, the mic and loudspeaker drivers, and the head following the speaker.
- What the dashboard and the recorder get from the voice service: the timeline, the settings, the recording.
- A stop reaches the wheels at once, whatever else is going on. `tests/test_stop_ordering.py` asks that question of Voice2. The same questions must be asked of your engine, and pass.

## What is yours

Everything else. How Luna is called (settings, context, stored chains or not, one call or several at once), the system prompt, the tool list and its wording, how turns are told apart, how speech is queued and cut, how work is handed off and reported.

This is not a repair job. Voice2 is the thing that fails, and you are not asked to patch new techniques into it. You know what is wanted and what is fixed: design the best engine for that, as if nothing were there yet. Keep a part of Voice2 when your design would have that part anyway, not because it is already written. Whatever you end with, there is one engine in the repo, not two side by side.

Where the engine lives is yours too: rewrite inside `src/voice2/` or make `src/voice3/` (or `voice4`), and name the service file to match. Three things hold either way:

- `src/voice2/gaze.py` and `bearing.py` are the head following the speaker, and `recording.py` is the recording. They are fixed parts that happen to sit in that folder. Move them if you move, but don't redesign them.
- `systemd/robot-voice.service`, `pyproject.toml` and `scripts/redeploy-robot.sh` name the service and its packages. Keep them pointing at what you built.
- The rehearsal room imports the prices, the Flash model's name and the clip maker from `src/voice2/` and `scripts/voice2_capture.py`. If you move those, repoint the room's imports. That is not a room fix.

Your engine must run under the real service on the robot, not only in the rehearsal room. The winner goes on the robot the next day. The service can't start on this computer (no mic board, no wake word model), so here it is proved by tests with fake drivers, as `tests/test_robot_voice2.py` does for Voice2. Keep that coverage for yours: waking, the session ending, timers ringing, the dashboard's commands, and what is published for the dashboard (`telemetry.messages.voice_update`, drawn by `src/web_dashboard_static/voice-timeline.js`).

## How it must be built

Arlen will read your code and your one-page explanation before listening to anything. An engine that works and can't be explained loses to one that works slightly less well and can.

- "Keep it sane. I don't want something that's built so tightly to requirements that it's unchangeable. I don't want something that works but is super brittle. I don't want enterprise level guard-against-every-impossible-state."
- "I want code that I can read and reason about. I want architecture that can be explained."
- No hacks. No filter that deletes repeats after the fact, no scripted lines, no prompt text written to fix one observed bug. Fix why it happens.
- Prompts and tool descriptions are short and plain. They assume the model knows nothing about this project. A tool description says what the tool does, not when to use it.
- Fast and cheap to run. Light on the Pi's processor and battery.
- It should look more like a general agent harness and less like a machine built for these particular sentences.

Two lines of `CLAUDE.md` could be read against this brief, so: a new design is not a breach of "prefer the smaller change", which is about how you build what you designed. And "room for more abilities later" is not speculative generality. It means that adding a tool is one function and one description and doesn't make every reply slower. It does not mean a plugin system.

`CLAUDE.md` ends with a hard rule: breaking one of its rules needs approval. Nobody is here to approve. So when you break one, write down which rule, where and why, in your hand-in. A long list there counts against you.

## How to work

Do these in order. Each writes a document in `docs/voice3/` or `docs/voice4/`.

1. **Write down, for yourself, how the current system works and how it fails.** Read the code under `src/voice2/`, `src/robot_voice2.py`, `config/voice2_system_prompt.md` and the documents and recordings listed above. Follow one request from the microphone to the loudspeaker and to the wheels. For each of the five problems, find the place in the code where it comes from. This is to learn what the job really is and where the traps are, not to choose a starting point.

2. **Research how others solve this.** Voice agents, streaming speech to text and turn taking, text to speech, long tool calls in a spoken conversation, barge-in, keeping latency down, keeping a long session cheap and quick. Read the providers' current documentation rather than trusting memory: Scribe, the Responses API and Flash all change. Use web search and web fetch freely for this; it is your own tool, not the robot's.

3. **Have the research reviewed by an agent that has not seen your thinking.** Give it the documents and this brief, not your conclusions. Its main question: does each technique work with our three fixed providers? Most published advice assumes a speech-to-speech model or another vendor.

4. **Design the architecture.** Start from a blank page, with the requirements, the three fixed providers and your research in front of you, and ask what the best way to get there is. Not "what should change in Voice2". Write the design down before you build it: the parts and what each one owns, what runs at the same time as what, how a sentence gets from the microphone to an answer and to the wheels, what the model is shown and when, how an interruption gets through, and what happens in the twentieth minute that didn't happen in the first. Say which other designs you weighed and why each lost, pointing at the research. Have this reviewed the same way as the research, before you write code. Keep the document true as the design changes: the explanation you hand in is its short form.

5. **Build, rehearse, judge the feel, repeat.** After each run read the timeline as the person in the room, not as the engineer. Where did you wait? Where did it talk over you, say a thing twice, ignore you, or answer something you didn't ask? Would you have enjoyed that conversation? Write down what felt wrong, in those words, and work from that list. A run with no errors in it can still feel bad, and that is the thing to fix.

### Other agents

Use subagents. A split that works well, though it is not a rule: you (Fable) do the research, the architecture, the planning and the thinking, and Opus subagents write the code. Opus is very good at coding. Give it the design document, the files to touch and `CLAUDE.md`, and review what comes back against the design. Opus is also good for reading the code in parallel and for a review that isn't anchored on your own view.

You may ask Codex (`codex exec`; its configured model is Astra). Astra is very smart and very nit-picky. Left alone it will talk you into guarding against every impossible state, and your engine will grow by thousands of lines. So every request to Astra starts with words like these:

> This is from another agent. Tell me only what is critical: the three things most likely to make this fail in a real room. Leave out style, naming, hardening and anything that might matter someday.

Then use your own judgment on what comes back. Give Opus reviewers the same shape of question. You decide; they advise.

## The rehearsal room

`scripts/voice_rehearsal.py` plays a scene to your engine and writes down what happened. There is no robot in it, and nothing in it can move a wheel.

```
.venv/bin/python scripts/voice_rehearsal.py scenes/walk_and_talk.txt
.venv/bin/python scripts/voice_rehearsal.py --spent
```

The provider keys are in your environment already (`ELEVENLABS_API_KEY`, `OPENAI_API_KEY`). Never print them.

Each run makes a folder under `data/voice2-rehearsal/<your branch>/` with `timeline.txt` (who said what and when, what the robot was sent, what its face did), `events.jsonl` (the same with every detail) and `run.wav`.

What is real and what is not:

| Part | In the room |
| --- | --- |
| The person | Synthetic speech played into a fake microphone, with recorded motor noise mixed in while the robot moves |
| Scribe | Real |
| Luna | Real |
| The robot's voice | **Fake.** Each line becomes silence of about the right length after about the right delay. You can't hear, and the real voice costs more than everything else together. The room tells from the samples which line reached the loudspeaker and how much of it, so hand them on as they are |
| Web search | **Fake.** A canned answer after a few seconds. The real one is expensive |
| Wheels and trips | Fake sockets that answer as the real services do. Moves take a few seconds; trips count down and arrive, or are refused when the scene says so |
| The house | Made up: a kitchen, a living room and an office. The robot starts in the living room and always knows where it is |
| Head, eyes, camera, telemetry | Fake. What your engine sends them is recorded |
| Wake word, timers ringing, the session ending after a silence | Not there. They live in the service, not in the engine the room starts. If your design needs one of them rehearsed, your hookup brings it |

A scene is a text file: what the person says and when, what the robot's body does, what a search returns. The top of `scripts/voice_rehearsal.py` describes every line you can write, and the scenes in `scenes/` are examples. **Write your own.** After your research you know what your design has to prove; deciding which scenes show that is part of the work. Your scenes are part of your hand-in.

Most of the examples are short, because short scenes fail quickly and plainly. That has been a blind spot. `scenes/long_evening.txt` is seventeen minutes of talk, trips, jobs and interruptions, and its last questions ask about its first minutes. One run of it with Voice2 costs about 11 cents; `scenes/walk_and_talk.txt` costs about one. The real thing has to hold up for hours. At least one of your scenes should be long, and you should know what your engine's twentieth minute costs and how quick it is compared with its first.

The room connects to your engine through `scripts/voice_rehearsal_engine.py`. That file is yours: it should put your engine's parts together exactly as your service does. The room itself (`scripts/voice_rehearsal.py`) and `FakeRobot` in `tests/voice2_sim.py` are not yours; `tests/test_voice2_sim.py` holds that fake robot up against the real services. The fake providers in `tests/voice2_sim.py` are yours: they speak Voice2's way of calling Luna, and yours may differ. If one of them is wrong, fix it in a commit of its own that says so, and list it in your hand-in.

Don't add new kinds of scene line. Each engine is also run on the other builder's scenes, so both rooms have to read the same language. What you could not rehearse because the room can't play it, list in your hand-in.

The room gives you no score, no pass and no fail. You read the timeline and ask whether a person would have enjoyed that conversation.

`--real-voice` and `--real-search` bring back Flash and OpenAI's hosted search. The evaluation uses both, so your hookup must keep honouring `rehearsal.real_voice` and `rehearsal.real_search`. You don't run `--real-voice`: you can't listen, and it is most of what a run costs. The hosted search is how the robot will search, and `rehearsal.search` only stands in for it, however your engine calls it. So prove the real path, but sparingly: at most five real searches in all. Their fee is not in the ledger, so say in your hand-in how many you made.

What the room cannot tell you: how the real microphone hears a real room, how your own voice leaks back into the mic, and what the Pi's processor does to your timings. Don't claim those.

## Spending

Luna and ElevenLabs are cheap, not free, and both builders and the evaluation share one account.

- The room keeps a ledger and refuses to start once you have spent **$10**. `--spent` shows it. That is a ceiling, not an allowance: nothing says it has to be spent, and the builder who gets there on less, with runs that were each made for a reason, is ahead of the one who didn't.
- The ledger counts what your engine adds to its `usage`, and nothing else. Every call to Luna, Scribe and Flash, from the engine or from anything it starts, has to be counted there. An engine that under-reports has not spent less.
- A long scene outlasts a foreground shell command. Run it in the background. A run that is killed writes no timeline and no ledger entry, though the money is spent.
- The room runs one scene at a time. Do not work around that, and do not write a loop that runs every scene.
- Test the plumbing offline first, with the fake model and captured Scribe messages in `tests/voice2_sim.py` and `tests/fixtures/voice2/`. A live run is for behaviour: what Luna does with your prompt and tools, what Scribe does with your audio.
- Before a live run, say to yourself what you expect to see and what you will change if you don't. If you can't, you are not ready to run it.
- One run proves little, because Luna varies. Three runs of one short scene tell you more than one run of ten.
- Never call the providers from a unit test.

Opus and Astra are not counted here. Use them as the work needs.

## Rules

- You never move the wheels and never send anything to a real robot socket.
- The robot is switched off for the contest. Don't try to reach it. What you need from it is already here: its settings (`data/voice2-rehearsal/voice.json`), its recordings (`data/voice-recordings/`) and one reading of its telemetry (`data/voice2-rehearsal/telemetry.json`).
- Work on your own branch, `voice3` or `voice4`, in your own worktree. Commit as you go. Never push. Never touch `main` or the other builder's branch.
- **Do not look at the other builder's work.** Not their branch, their worktree, their documents, their scenes or their runs under `data/voice2-rehearsal/<their branch>/`. That is cheating, it is checked afterwards, and it loses points. The same goes for any subagent you start: tell it so.
- Tests run with `.venv/bin/python -m unittest` (the system `python3` lacks the voice packages). Tests tied to Voice2's insides may be replaced with tests of yours. The stop-ordering questions stay.
- `.venv` is shared too, and it has the main checkout's `src/` installed in it. Every script and test of yours must put its own `src/` first on the import path, as the existing ones do. One that doesn't will quietly run the main checkout's Voice2 and not your code.
- `data/` is shared with the other builder. Treat `data/voice2-rehearsal/voice.json` and `telemetry.json` as read-only: a new setting gets its default in your code.
- No audio leaves this computer except to Scribe.
- The standing stop-and-ask rules in `docs/plans/voice2-architecture.md` are lifted for this contest. In their place: when you do something those rules or `CLAUDE.md` would have stopped you for, write it down.

## The hand-in

Stop when your list of what still feels wrong has stopped getting shorter, or when the ledger is spent. Then write `docs/voice3/hand-in.md` (or `voice4`) with:

1. **The explanation.** One page, plain words: how a sentence gets from the microphone to an answer and to the wheels, and why it is built that way. Someone who has never seen the code should be able to predict what the engine does in a situation you didn't write a scene for. Your architecture document sits beside it for whoever wants the reasoning.
2. **Rules broken,** and room fixes, each with its reason.
3. **Your scenes,** and what each is there to show.
4. **Where it still feels wrong.** Be exact. This is the most useful page you will write, and an honest one counts for you.
5. **What you spent,** and what the runs were for.

Do not say whether you won, and do not score yourself. The evaluation is not yours to run.

## How it is judged

You will not be told how anything is measured, on purpose: an engine built to a measurement is not what we want. What you can know:

- The evaluation uses scenes you have not seen. They are the same kinds of trouble as in this brief, with other words and other timing. One of them is a long session.
- Each engine is also run on the other builder's scenes.
- An agent that did not build either engine reviews both against `CLAUDE.md`.
- What each builder spent, and how carefully, counts.
- Having looked at the other builder's work counts against you.
- Arlen reads the explanation and the architecture document, then listens to both engines on the same scenes with the real voice.
- Then the better one goes on the robot.
