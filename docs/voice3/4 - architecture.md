# Voice3: the architecture

Written before any code. Where a choice rests on something measured, the measurement is in
`2 - research.md` and the review of it in `3 - research review.md`.

## The idea in one paragraph

There is **one conversation**, and it is a list: what the person said, what the robot said aloud, what the robot
did and how it turned out, in the order it happened. The model is shown that list and nothing else. Every tool
call is a piece of work that runs beside the conversation, and its result is one more line in the list. The model
is asked **whenever the list holds something it has not seen**, and never otherwise. Speech is a queue fed by
the model's words. Hearing turns sound into words, and only words ever change what the robot does.

Everything below follows from those four sentences. Voice2 made each utterance a job with a private conversation of
its own; its repeats, its overlapping replies and its slow tools came from reconciling those jobs. Here there is
nothing to reconcile.

## The parts, and what each owns

| Part | File | Owns | Never does |
|---|---|---|---|
| Ears | `voice3/ears.py` | The Scribe connection. Turns mic frames into `partial` and `commit` events, each with how loud the words were. | Decide what words mean. |
| Conversation | `voice3/conversation.py` | The list (the "log"), and every decision: when to ask the model, what a reply replaces, when the session is over. One task reads one queue of events, so no two decisions race. | Talk to a provider or a socket. |
| Model | `voice3/model.py` | One call to Luna: builds the input from the log, streams the reply, hands sentences to the mouth and calls to the conversation as they arrive. | Run more than one call at a time. |
| Mouth | `voice3/mouth.py` | The speech queue and the loudspeaker. Knows, to the sample, what has sounded. Pauses, resumes, cuts. | Decide what to say. |
| Tools | `voice3/tools.py` | The table of tools and what each does. A tool is a plain async function that returns its result. | Know about turns or speech. |
| Wheels | `voice3/wheels.py` | The motion and nav sockets, the order wheel work runs in, and the stop rule. | Move for anything heard before a stop. |
| Words | `voice3/words.py` | Two phrase lists: stops, and acknowledgements. | Anything else. |
| Service | `robot_voice3.py` | The mic board, the wake word, the session's start and end, timers, the dashboard's commands, telemetry, the recording. | Take part in the conversation. |

`flash.py`, `usage.py`, `gaze.py`, `bearing.py` and `recording.py` move to `voice3/` as they are.

## The log

The log is a Python list of the items the Responses API takes, in the order things happened:

- **What the person said**: a `user` message. It begins with the time and, when the words were quiet, says so:
  `[14:05:32] Go to the kitchen.` or `[14:05:40, quiet] Now there's nine of them.`
- **What the robot said**: an `assistant` message holding only words that came out of the loudspeaker. A sentence
  cut short is kept up to the last word heard and ends in a dash. A sentence that never sounded is not there.
- **What the robot did**: the model's `function_call`, followed by its `function_call_output`.
- **What happened by itself**: a `developer` message. A session starting (the date, the notes file, timers still
  running), a timer going off, and the late result of a tool (see below).

The model is given: one `developer` message with the prompt, then the log. That is all. Nothing is appended to
the prompt, so the prompt and the tool list are the same bytes on every call and the provider's cache covers
them and every older line of the log (measured: 1,941 of 1,944 tokens read from cache). Calls are stateless
(`store=False`, no `previous_response_id`), because the log has to be editable: a sentence the person talked
over must be shortened, and a stored chain cannot be.

Time, notes, the to-do list and timers used to be pasted into the instructions on every call, which made every
call miss the cache. Here they are ordinary lines: the time is on each thing heard, notes and running timers are
told once when a session starts, and the to-do list is the model's own `update_todos` call, which it can see.

### Words that are about to be said

A reply's words are in the log from the moment the model writes them, shown as said, because a second call made
while they are still playing must not say them again (problem 2). The item holds its sentences, and each sentence
renders as its full text until it has sounded, and from then on as exactly what was heard. A sentence that is
dropped renders as nothing. So the log is always "what was said, or is about to be", and it becomes "what was said"
as the loudspeaker catches up. The one inexact moment is a call made between a sentence being written and its
being cut off; the next call sees the truth.

### A tool still running

The API wants an output for every call it is shown. When the model is asked while a call is still running, that
call's output reads `Still running. You will be told when it finishes.`, and when it does finish its result
arrives as a `developer` line: `[14:07:02] navigate_to finished: arrived at kitchen.` A call that finished before
the model was next asked simply has its result as its output. Nothing in the log is ever rewritten after the model
has seen it, except a sentence shrinking to what was heard.

## When the model is asked

```
ask when:   no call to the model is in flight
            and the log has something the model has not seen

something new is:   words from the person               -> ask at once
                    a tool's result, a timer             -> ask once the other calls made in the same
                                                            reply are done too, or after one second
```

That is the whole agent loop. It has no notion of a "turn" or a "request". Three behaviours fall out of it:

- **Tools at once.** Every call in a reply starts as the stream delivers it, each as its own task. Nothing waits
  for another, except the wheels (below).
- **Several steps.** Luna often makes one call per reply (measured: asked to dance, it set a face first and drove
  in the next reply, 16 of 16). After a result comes back it is asked again, so the work goes on until a reply
  makes no call. The one-second wait is so that tools called together are answered together.
- **Walking and talking.** "Go to the kitchen" gets a few words and `navigate_to`. Nothing is new, so the model
  rests. "Tell me a joke" is new, so it is asked; `navigate_to` shows as still running, and it tells the joke.
  The arrival is new, so it is asked, and it says it has arrived, and dances if that was asked. A search, a move
  and a timer work the same way. There is no class of "slow tool": a tool is slow if the person speaks before it
  is done.

A reply that asks for nothing new and says nothing ends the loop until something happens. Luna was measured
giving a status line when asked again with only a running search to look at (4 of 5). The cure has two halves:
it is not asked again when nothing has come back (the rule above), and when it is asked for another reason, the
prompt has told it in general terms that a running tool is not news (9 of 10 silent, measured).

**Limits.** `max_steps` and `max_minutes` from the dashboard bound the work done for one thing the person said:
calls to the model, and minutes, since the robot last answered the person. Past either, the model is asked once
more with `tool_choice="none"`, to say how far it got, and then rests until the person speaks.

**Thinking.** `reasoning.effort` is `none` on every call. Conversation needs the speed (first words in 0.30 to
0.45 s). Switching effort between calls would change the cached prefix, so it is one setting for all. For a long
job the model's thinking is its steps and its to-do list. If rehearsals show it fumbling multi-step work, this is
the setting to revisit, and the cost is known: reasoning items must then be replayed in the log.

## The path from the microphone to an answer and the wheels

```
mic frame ──> Ears ──(Scribe)──> partial / commit ──> Conversation ──> log
                                                          │
                                  stop phrase? ───────────┼──> Wheels.halt, Mouth.cut   (no model)
                                                          │
                                                          └──> Model (one call) ──> sentences ──> Mouth ──> loudspeaker
                                                                              └──> calls ──> tasks ──> Tools / Wheels
                                                                                               │
                                                             log <── results ──────────────────┘
```

A request that is spoken, in times measured on this computer: the person stops talking; Scribe commits 0.8 s
later (its silence setting of 0.6 s is the dashboard's); Luna's first words come 0.3 to 0.45 s after that; the
first sentence goes to Flash as soon as it ends; Flash's first sound is 0.35 s later. So about **1.7 s from the
last word to the first sound**, and a tool named in the same reply starts about when the first sentence is
complete, before it has been spoken. Voice2's median was 3.2 s.

### Ears

- **One stream for the whole session.** Every frame goes to Scribe, so Scribe's clock is the mic's clock and its
  word times can be laid over the mic's levels. A frame is replaced by silence when the mic has been below a
  floor for a second. The floor (RMS 300 at the board's gain of 30, where Voice2 had it) is far under any speech
  (540 and up in the real recordings) and well over the robot's own voice after echo cancelling (21 to 72). I keep
  it because the room cannot tell me what Scribe does with the robot's own faint voice, and the recordings say
  the floor keeps it out.
- **Commits.** Scribe's own end-of-speech detection commits, as now. Scribe was measured holding quiet words
  forever under motor noise, sending the same partial every second. So: when two partials in a row are the same,
  the ears ask for the commit themselves.
- **How loud.** Scribe sends each word's start and end (`include_timestamps`). The loudness of an utterance is
  the level the mic stayed under for nine tenths of that span. It is called `quiet` below a bar of RMS 1,000 at
  gain 30, or below one and a half times the level of the second before the words, whichever is higher, so that
  motor noise does not make a murmur count as loud. This is a hint for the model and for one rule of the mouth.
  It is not a gate: quiet words are heard, logged and judged like any others. The real recordings show loudness
  does not separate speech for the robot from speech that is not ("End session." came in at 540 to 800, like the
  aside), so nothing may depend on it being right.

### Who the words are for

The model decides, in the same call it would answer with. The prompt says it hears a whole room through one
microphone and should answer what is said to it and stay out of what is not, and it has a tool, `say_nothing`.
Measured with this arrangement: 31 of 34 lines judged right; fragments ("Can you-", "So, I was thinking") left
alone 15 of 15, and the whole request acted on when its second half came, 9 of 9; real requests still answered
after six overheard lines in a row, 24 of 24.

A `say_nothing` call stays in the log. Measured: with it kept, the robot later announced its arrival properly;
with it dropped, it took the overheard line as part of the conversation.

A fragment needs no machinery. It is a line in the log; the rest of the sentence is the next line; the model
reads both.

### Words that act without the model

Only **stop**. A stop phrase (the list Voice2 had: "stop", "halt", "freeze", "arrête", and so on, the whole of
what was said give or take "Bloop", "please", "okay") halts the wheels, cuts the speech, and cancels every tool
still running and any call to the model in flight. It acts on a partial too, and at any loudness. Then the words
go in the log like any others and the model is asked, so the robot can say "okay".

There is no list for "be quiet" or "wait". The mouth's rule below covers them as fast, and the model answers them.

### Mouth

Sentences are cut from the model's stream as they end, synthesized one ahead, and played in order. The mouth
writes each sentence's sound to the loudspeaker and knows by the clock how much of it has played.

The rules for being spoken to while speaking:

1. **Sound alone changes nothing.** Only words do. A slammed door, the motors, a television without words the
   robot can make out: the sentence in the air carries on and the next one starts on time. This is the cure for
   problem 5, where any partial held every reply.
2. **An acknowledgement changes nothing.** A commit that is only "mm-hmm", "okay", "yeah", "right", "uh-huh", "I
   see" (or French "oui", "d'accord"), heard while the robot is speaking, is noted on the timeline and dropped.
   It is not sent to the model. The same words when the robot is silent are an answer ("Shall I go?" "Okay."),
   and go to the model like anything else (measured: acted on 12 of 12).
3. **Loud words that are not an acknowledgement make the mouth wait.** When a partial or a commit is loud and is
   not an acknowledgement, the sentence in the air pauses where it is and no new one starts. The model is asked
   as soon as the commit arrives. If it calls `say_nothing`, the speech picks up where it paused and nothing is
   lost. If it answers, the paused sentence is cut there, the sentences behind it are dropped, and the answer is
   spoken. A pause lasts three seconds at most, and one utterance can cause only one, so steady loud talk in the
   room cannot hold the robot silent.
4. **Quiet words do not make it wait.** They are still judged. If the model answers them, its answer replaces the
   speech as in rule 3, a moment later.

So "Why?" in the middle of an answer is answered, "mm-hmm" costs nothing, and an aside across the room costs
nothing. What the person heard is exact in every case: the mouth shortens the log's sentence to the samples
played.

Who replaces whom: a reply to **the person's words** replaces whatever speech has not sounded, because the person
took the floor. A reply to **a result** (the search came back during the joke) queues behind what is being said.
Nothing is ever said twice, because nothing is in two queues.

### Wheels

One piece of wheel work runs at a time. Each wheel call carries `heard_at`: when the person said the words the
robot was answering when the call was made. Calls made by a reply to the person carry those words' time; calls
made after a result carry the time of the last words the robot answered.

- Calls with **the same** `heard_at` run in the order they were made. If one fails or is refused, those waiting
  behind it are not run, and each is told why. This is "go forward, then turn left", in one reply or over several.
- A call with a **newer** `heard_at` takes the wheels: the work under way ends and is told "a newer request took
  the wheels".
- **Stop.** `halt(heard_at)` records `stopped_at` and sends the stop to both receivers. A call may move only if
  its `heard_at` is after the last stop. The motion service and the nav node apply the same test themselves, so a
  call already on its way is refused there. After a stop, only words heard after it can move the robot: a result
  arriving later, a timer, or a reply already in flight carry an older time and are refused. This is Voice2's
  rule, kept, and `tests/test_stop_ordering.py` asks its seven questions of this `Wheels`.

A trip is a tool call like any other: `navigate_to` returns when the trip is over. If the trip is refused, the
result says so at once, the model is asked, and it tells the person. "Go to the kitchen, then dance" needs
nothing special: the arrival is a result, the model is asked, and it dances. If the trip failed, the result says
so and the model sees there is nothing to dance about.

### Telling the truth about what it did

Words about an action come in two places: before it ("Okay, watch this"), in the same reply as the call, and
after it, in the reply that has the result in front of it. A refused dance was measured being reported as refused
3 times of 4. There is no path by which a result fails to reach the model, and no path by which the model is told
something sounded that did not.

## What runs at the same time

| Task | How many | Lives |
|---|---|---|
| Ears: mic to Scribe, and Scribe's messages back | 1 | the session |
| Conversation: reads the event queue, decides | 1 | the session |
| A call to the model | 0 or 1 | one reply |
| A tool | any number | until its result |
| Mouth: synthesize ahead, play in order | 1 | the session |
| Service: timers, the dashboard's look, the head following the voice | as now | as now |

Everything talks to the conversation through one queue of events (`heard`, `reply_ended`, `tool_ended`,
`sentence_ended`, `timer`). The conversation is the only writer of the log. There are no locks.

## The tools

General ones only, each a plain function, listed in one table with its schema:

`say_nothing`, `end_session`, `move`, `turn`, `drive`, `stop_moving`, `navigate_to`, `check_navigation`,
`cancel_navigation`, `create_place`, `where_am_i`, `check_distances`, `check_health`, `look`, `move_head`,
`move_eyes`, `set_expression`, `inspect_speaker_direction`, `search_web`, `wait`, `set_timer`, `cancel_timer`,
`add_note`, `remove_note`, `update_todos`.

- Voice2's `start_job` is gone: it was a way to speak, and the model can speak.
- `search_web(query)` is a function. It makes its own call to Luna with the provider's web search and returns a
  short answer. Declaring the hosted search in the main tool list made every call about 0.3 s slower and blocked
  the reply while it ran (measured by Voice2's builders: first words 1.72 s against 0.53 s).
- A picture from `look` goes in the log after its result. Only the two newest pictures are kept as pictures;
  older ones become a line saying a picture was taken.
- A tool description says what the tool does and what it returns. When to use it is the model's business.
- Adding an ability is adding a function and a row. It joins the cached prefix; it slows nothing.

The body: `set_expression` takes its seconds and goes back to neutral by itself. The head faces the person from
the wake word on (`gaze.py`, unchanged); `move_head` wins for its seconds, then the head looks back.

## The prompt

Short, and about the situation, not about bugs. In substance:

- Who it is and that its words are spoken aloud: short sentences, numbers as words, no markup. The personality.
- It hears the whole room through one microphone as a transcript; each line says when it was heard and whether it
  was quiet; answer what is said to you, stay out of what is not, and for those and for half-sentences call
  `say_nothing`.
- When you act, say a few words and call the tools in the same reply. A tool that takes time shows as still
  running; you are told when it finishes, and until then there is nothing new to say about it.
- Say goodbye and call `end_session` when the person is done.

## The session's edges

- **Waking.** The service hears the wake word, plays its chime and starts a session. The audio around the wake
  word goes to Scribe first. If the last session ended less than ten minutes ago the log carries on, with a line
  saying the robot slept and was woken.
- **Ending when asked.** The model says goodbye and calls `end_session`; the session ends when the goodbye has
  sounded. The dashboard's end button ends it at once.
- **Ending by itself.** After `session_idle_secs` in which the robot neither spoke, nor had a tool running, nor
  answered anything. Lines it left alone do not count, so a television cannot keep a session open, and a trip
  under way does keep it open.
- **Timers** belong to the service and outlive a session. One going off is a line in the log, or wakes the robot.

## Minute twenty against minute one

What grows is the log. Speech is about 150 tokens a minute; with tool traffic and left-alone lines I expect 300
to 500. So at minute twenty a call carries the prompt and tools (about 2,500 tokens) plus 6,000 to 10,000 of log,
nearly all of it read from cache at a tenth of the price: about $0.0002 a call against $0.00005 at minute one.
Voice2 re-sent about 6,000 tokens uncached on every call and spent $0.19 on its 17-minute scene; I expect under
$0.05 for a scene of that length.

Latency should not move: the cached prefix is the same bytes, and a new line is appended, never inserted. I have
only measured first-word time at 2,000 tokens. The long scene must show it at 10,000, and the hand-in will say
what it showed.

Memory: nothing falls off the end. Voice2 kept 40 entries. When the log passes 40,000 tokens (well over an hour)
the oldest half is replaced, in one step, by a summary made by one call to Luna, so the cache is rebuilt once
and not on every call. A call and its result are never split. This is the last thing to be built, and an hour's
session does not reach it.

The silence habit is the risk I cannot rule out from probes: a log full of `say_nothing` might teach the model to
stay silent. Six in a row did not (24 of 24 answered). The long scene has to show an hour's worth does not.

## What I weighed, and why each lost

- **A job per utterance, each with its own chain (Voice2).** Jobs must be told about each other, and every
  mechanism for that leaked: repeats, two replies at once, sequential tools. See `1 - how voice2 works and
  fails.md`.
- **Two models: a quick talker and a slow worker.** The usual answer to "walk and talk". It lost because the
  model is fixed at one, Luna already answers in under half a second with thinking off, and two minds mean two
  accounts of the conversation to reconcile, which is the Voice2 problem again.
- **A separate small call to judge "is this for me?" or "have they finished?" before the real call.** It adds
  0.3 to 0.4 s to every reply. The real call can decide and answer in one go, and was measured doing so.
- **The usual agent loop: wait for every tool, then ask again.** Simple, and it cannot walk and talk: a trip
  holds the loop for two minutes. Making trips a special case is how Voice2 got its second kind of request.
- **Two classes of tool, quick ones that return and slow ones that return "started".** Close to what I chose, and
  what Pipecat and LiveKit do. It lost on a detail of this robot: the motion service answers only when a move is
  over, so "started" against "refused at once" would need a timer per call. With every call a task there is one
  rule and no timer. The model's view is the same in both designs (probed: placeholder, then a late line).
- **Cutting the robot off on any speech (ordinary barge-in), or on loudness.** The first throws away the answer
  on "okay" (seen in the 28 December recording). The second cannot work on this mic: motor noise is as loud as
  a quiet voice, and bumps are louder than speech.
- **A voice detector or turn model on the Pi.** More processor on a small computer, and a second opinion to
  reconcile with Scribe's, which is fixed and already commits.
- **Starting the model on a partial, to answer sooner.** Partials come once a second and a one-word utterance has
  none, so the gain is small and uneven, and a wrong guess has to be unsaid.
- **Letting the provider keep the conversation (`previous_response_id`).** What was said cannot be corrected when
  the person talks over it.
- **Phrase lists for more than stop and acknowledgements.** Lists are fast and blind. Stop earns one because
  wheels must stop at once; acknowledgements earn one because asking the model costs the pause it would decide
  about. Everything else the model reads.
- **A filter that drops a repeated sentence.** A patch over the cause. The brief forbids it and the design does
  not need it.

## What can still go wrong, said now

1. **A television, or two people talking steadily.** Every sentence Scribe commits costs one cheap call that ends
   in `say_nothing`, about one a second at worst. The robot stays usable (no rule waits for quiet), but a real
   request arriving while such a call is in flight waits for it, up to half a second. Untestable in the room
   beyond a few `aside` lines.
2. **Short words over the robot.** "Why?" has no partial, so the robot talks on until the commit, about 0.8 s
   after the word, and only then pauses or answers. A person would stop sooner.
3. **The loudness hint on the real mic.** A guess at one gain in one room. If it is wrong the robot either pauses
   for an aside (up to three seconds) or talks on over an interruption for a second longer. Neither loses a
   request.
4. **A reply in flight when the person speaks** is left to finish (about a second) before the new words are
   judged. It keeps the loop to one call at a time; it costs that second in the worst case.
5. **The robot's own voice.** The floor rests on three recordings. If the echo canceller does worse in another
   room, the robot will hear itself, as quiet lines it should leave alone.

## Where this lives in the repository

`src/voice3/` and `src/robot_voice3.py`, with `src/voice2/`, `src/robot_voice2.py` and the tests of Voice2's
insides removed once Voice3 passes its own, so that one engine remains. `systemd/robot-voice.service`,
`pyproject.toml`, `scripts/redeploy-robot.sh` and the rehearsal room's three imports are repointed. The
dashboard's settings file and `src/config/voice2.py` stay as they are: the settings are the dashboard's.
