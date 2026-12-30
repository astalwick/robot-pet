# Voice3: the architecture

Written before any code, then changed where two independent reviews were right (`5 - architecture review.md`
says what changed and why). Where a choice rests on something measured, the measurement is in `2 - research.md`,
`3 - research review.md` or the review of this document.

Then kept true while building. This is what is in the repository. Where the build left the design, the
paragraph says so and why, and `6 - rehearsals.md` has the evidence. The changes that matter:

- The model thinks a little (`effort` is `low`, where the design had it off).
- It is asked again after the tools it starts, and not only when they finish.
- A tool's few opening words are spoken only when the reply has no words of its own.
- The goodbye is carried by `end_session`.
- An acknowledgement said over the robot's speech goes in the log where it was heard: what the robot went on
  to say comes after it. It still does not stop the speech. The model is asked about it only when the robot
  had nothing more to say after it.
- The model is never asked while the mouth still has words to say, unless a person has stopped it.
- Silence is one tool that gives its reason. Only `asked_to_wait` drops the rest of a stopped answer, but
  for the few words of a tool that is still running.
- A tool that a stop ended says in its result that it was under way.
- A reply to a tool's news that has nothing to add leaves no trace in the log.
- A slow tool that has ended shows its result where its call is, once the model has answered the news of it.
- A tool that has started is told in a line of its own, as one that has finished is.
- A tool that the model's own newer call ended is not told as news: its result goes where its call is.
- When Scribe cannot be reached, whatever is under way stops, as if the person had said stop.
- A tool seen still running shows the few words the person heard at its start, so they are not said again.
- The summary of a long log was built after all, and sooner than designed: past 40,000 letters, not 40,000
  tokens. A cached log turned out cheap but not quick.

## The idea in one paragraph

There is **one conversation**, and it is a list: what the person said, what the robot said aloud, what the robot
did and how it turned out, in the order it happened. The model is shown that list and nothing else. Every tool
call is a piece of work that runs beside the conversation, and its result is one more line in the list. The model
is asked **whenever the list holds something it has not seen**, and never otherwise. Speech is a queue fed by
the model's words, and the list holds only the words that came out of the loudspeaker. Hearing turns sound into
words, and only words ever change what the robot does.

Everything below follows from those four sentences. Voice2 made each utterance a job with a private conversation of
its own; its repeats, its overlapping replies and its slow tools came from reconciling those jobs. Here there is
nothing to reconcile.

## The parts, and what each owns

| Part | File | Owns | Never does |
|---|---|---|---|
| Ears | `voice3/ears.py` | The Scribe connection. Turns mic frames into `partial` and `commit` events, each with how loud the words were. | Decide what words mean. |
| Conversation | `voice3/conversation.py` | The list (the "log"), how it is shown to the model, and every decision: when to ask the model, what a reply replaces, when the session is over. One task reads one queue of events, so no two decisions race. | Talk to a provider or a socket. |
| Model | `voice3/model.py` | One call to Luna: streams the reply as pieces (a sentence, a tool's few opening words, a tool call) as each is complete. The search's own call, and the call that writes notes on a long log. Each call runs to its end and is counted in `usage`, also when whoever asked for it was cancelled: the provider says what a call used only when it ends. | Know about the log or the mouth. |
| Mouth | `voice3/mouth.py` | The speech queue and the loudspeaker. Knows by the clock what has sounded. Pauses, resumes, cuts. | Decide what to say. |
| Tools | `voice3/tools.py` | The table of tools and what each does. A tool is a plain async function that returns its result. | Know about turns or speech. |
| Wheels | `voice3/wheels.py` | The motion and nav sockets, the order wheel work runs in, and the stop rule. | Move for anything heard before a stop. |
| Words | `voice3/words.py` | Two phrase lists, stops and acknowledgements, and the rule for a sound that broke off. | Anything else. |
| Service | `robot_voice3.py` | The mic board, the wake word, the session's start and end, the log and the timers between sessions, the dashboard's commands, telemetry, the recording. | Take part in the conversation. |

`flash.py`, `usage.py`, `gaze.py`, `bearing.py` and `recording.py` move to `voice3/` as they are.

## The log

The log is a Python list, in the order things happened, of three kinds of entry:

- **What the person said**: a `user` message. It begins with the time and, when the words were quiet, says so:
  `[14:05:32] Go to the kitchen.` or `[14:05:40, quiet] Now there's nine of them.`
- **A reply of the robot's**: the sentences it wrote and the tool calls it made. It is shown to the model as an
  `assistant` message holding only the words that came out of the loudspeaker, then each `function_call` with
  its `function_call_output`. A sentence cut short is shown up to the last word heard and ends in a dash. A
  sentence that never sounded is not shown.
- **What happened by itself**: a `developer` message. A session starting (the date, the notes file, the saved
  places, timers still running), a timer going off, and the late result of a tool (see below).

The model is given: one `developer` message with the prompt, the to-do list while there is one, then the log.
That is all. Nothing is appended to
the prompt, so the prompt and the tool list are the same bytes on every call and the provider's cache covers
them and every older line of the log (measured: 1,941 of 1,944 tokens read from cache). Calls are stateless
(`store=False`, no `previous_response_id`), because the log has to say what was heard, and a stored chain says
what was written.

Time, notes, the to-do list and timers used to be pasted into the instructions on every call, which made every
call miss the cache. Here they are ordinary lines: the time is on each thing heard, notes, places and running
timers are told once when a session starts. The to-do list is kept by the engine and shown in a line of its own
straight after the prompt, so it is still there when the older half of the log has been put away as notes. A
call after the list changes misses the cache for the log once; the prompt is still read from it.

### Words not yet said

At every call the log shows exactly what has sounded up to that instant. What the mouth still holds follows the
reply it belongs to as one `developer` line that is made for that call and never stored:

```
assistant   A rainbow forms when sunlight—
developer   You stopped speaking there to listen. Not yet said aloud: "passes through raindrops in the
            air. Each drop bends the light and splits it into colours."
user        [14:05:35] Why?
```

So the model knows what the person has heard, what they have not, and so what there is to answer from, say
again, or leave unsaid. Nothing is ever shown as said that was not.

The line appears only when a person has stopped the mouth. The design also asked the model while the mouth
was still talking (a search came back during a joke), with a line that read "You are still saying this". Asked
in that state, Luna wrote the unsaid part again in new words: the fifth rehearsal heard an explanation start
over after "Mm-hmm". Asked once everything was said, it had nothing to add 24 times of 24. So it is never
asked in that state (next section).

The first version of this design showed a reply's words as said from the moment they were written. Both
reviewers found the same fault: asked "Why?" two words into an answer, the model would see its whole answer as
already given. Measured with the line above, placed before the person's words, 4 calls each: "Why?" answered
(3, and once a face first); "What time is it?" answered 4; "Wait, sunlight or any light?" answered 4; an aside,
quiet or loud, left alone 8 of 8. The same line placed after the person's words did much worse (the time
question ignored 3 of 4), so the order is part of the design.

### A tool still running

The API wants an output for every call it is shown. When the model is asked while a call is still running, that
call's output reads `Started. It goes on by itself, and you will be told when it finishes.`, or, when the tool
began with a few words, `Started, and the person has heard: “On my way.” It goes on by itself…` (without the
words there, the model said them again in new ones about one time in three). When it does
finish its result arrives as a `developer` line at the end of the log, where news is looked for:
`[14:07:02] navigate_to finished: arrived at kitchen.` A call that finished before the model was next asked
simply has its result as its output.

The start is told the same way. When the model is asked only because its tools are under way, the newest
line of the log says so: `[14:05:34] navigate_to started.` Every other time it is asked, the newest line is
what is new (words heard, a timer, a tool that finished), and that is where it looks. Without the line it
found nothing new there and went looking for something to do: on one question from the ninth rehearsal it
stopped its own move 9 times in 48, and once in 96 with the line. The line is added once and stays.

Once the model has answered the news of an ending, the result also takes the call's place, and the line stays where it is.
The design left the call reading "Still running" for good. After three trips the log then showed three trips
still running, and Luna, asked about the fourth, stopped it or checked on it or ended the session (16 times of
48 on one question from the seventh rehearsal). Two other ways of mending it were worse, each on 12 calls: the
result put in place at once made the robot silent at its arrival 8 times, and a note in place saying "it is
over" made it repeat its last answer 10 times. Rewriting an old line means the provider's cache misses from
that line on, once for each slow tool.

**A tool the model ended itself is not news.** "Go to the kitchen... no, the office": the second trip takes the
wheels and so ends the first. The wheels know they did that, and say so: the first trip's result is
`cancelled`, with the note a move cut short carries ("ended early, by a newer move or by stop_moving"), and
it goes straight to where its call is, with no line of its own. Any agent harness does the same when the
model stops one of its own tasks. Told as news, with the nav node's own words for it (`ok`, `accepted`,
`cancelled`), the model reported it: after "Changing course to the office." the twelfth rehearsal heard "The
kitchen trip was canceled. I'm heading to the office instead." On that question the model said something of
the kind 8 times in 32 and checked the trip 18 times; with the rule, 3 and 6.

## When the model is asked

```
ask when:   no call to the model is in flight, nobody is in the middle of a loud sentence,
            the mouth has said what it had or has been stopped by a person,
            and the log has something the model has not seen

something new is:   words from the person, a timer
                    a tool that started or finished (one that has only just started gets half a
                    second to finish first)
never new:          say_nothing and end_session
```

Words that take the floor stop the mouth (see Mouth, rule 3), so they are answered at once. Everything else
that happens during an answer waits for its last sentence: a result, a timer, a quiet line from across the
room, an "mm-hmm". The price is that a timer going off in the middle of a long answer is announced after it.

That is the whole agent loop, and it is the ordinary one (call, result, ask again) with one difference: it does
not wait for a tool that is still running. A tool still running half a second after it started is shown as
still running, and the model is asked then.

The design asked only when a tool finished. The first rehearsal showed why that is not enough: asked for "a
joke, and go to the office", Luna starts the trip and keeps the joke for when it is next asked, as it would in
any agent loop, and nobody asked. Asked again with the trip shown running, it tells the joke (18 of 18 single
questions) or, with nothing owed, calls `say_nothing` (53 of 54). The cost is one short call for each reply that
starts something slow.

The ask waits for the mouth so that everything the model has written shows as said when it is asked. Shown
its own sentence as "still being said", it tended to say it again (6 of 6 in one probe, and the fifth
rehearsal). So a result that arrives in the middle of a sentence is answered about a second after the
sentence, not straight behind it.

Four behaviours fall out of the rule:

- **Tools at once.** Every call in a reply starts as the stream delivers it, each as its own task. Nothing waits
  for another, except the wheels (below).
- **Several steps.** Luna nearly always writes one kind of thing per reply: calls, or words (measured for the
  review, first replies to four requests that need a tool: words beside the call in 0 of 24, 10 of 24 and 0 of
  16 under three wordings of the prompt, and never for a search). So a request is usually several replies:
  "How are you doing?" can be a smile, then the words. Each reply takes about half a second. After its tools
  the model is asked again, so the work goes on until a reply makes no call. The half-second wait is so that
  quick tools called together are answered together, with their results in place.
- **Words at the start of slow work.** Because Luna does not write words beside a call, and the brief already
  knew a prompt cannot make it, the tools that take time (`search_web`, `navigate_to`, `move`, `turn`, `drive`,
  `look`) each take a first argument `say`: a few words to say aloud as the work starts. The schema makes it
  required, so the words are the model's own and arrive in the same reply as the call (measured: 14 of 14 calls
  carried sensible words, such as "I'll check tomorrow's forecast."). They go to the mouth as soon as they are
  written, before the rest of the call has arrived. They are spoken only when the reply has no words of its
  own: when Luna does write both, it writes the same sentence twice, and the first rehearsal heard "I'm heading
  to the kitchen." two times in a row. `end_session` carries the goodbye the same way: told to "say goodbye and
  call end_session", Luna did one or the other.
- **Walking and talking.** `navigate_to` says "On my way" and starts. The model is asked once more, sees the
  trip running, has nothing to add and calls `say_nothing`. After that nothing is new, so it rests. "Tell me a
  joke" is new, so it is asked; `navigate_to` shows as still running, and it tells the joke. The arrival is
  new, so it is asked, and it says it has arrived, and dances if that was asked. A search, a move and a timer
  work the same way.

A reply that makes no call ends the loop until something happens. So does `say_nothing`:
silence is a whole answer, and asking "what next?" after it would only invite words.

**What was asked stays in flight until the model lets it go.** A job is a chain: a tool ends, the model is
asked, and its reply starts the next tool. A chain breaks wherever a reply starts nothing, and two such breaks
happened on the robot. Words arrived just as a tool ended, the model answered the words (`say_nothing` to the
television), and a tour of two rooms died on "Then the kid asks what's next to do". And the model said "I'll go
to the living room next and check the floor there." and called no tool to go.

So the engine keeps a list, `in_flight`: what was asked for and took a tool to do, in the person's own words,
by when it was heard. A request goes on the list when its first tool starts.

When the list is not empty, nothing is running and there is no news to tell the model, the engine asks once
more. That call is given one more line after the log, for that call only: "You were asked: (the words).
Nothing is under way now. If something is left that you can do, do it now: call its tool. If not, call
say_nothing: all of it is done, or you have said what you could not do, or the person no longer wants it."
A tool started in answer keeps the job going. Anything else empties the list. So does "stop", and a request
that reaches its limit of steps or minutes comes off it.

Going quiet does not empty the list. Only the model's answer to that question does.

The question waits until nothing at all is running, not until nothing is running for that one request. The
first rehearsal asked per request, and was wrong: the model often starts a job's next step in its answer to
other words ("I'm Bloop. I'll check the office next."), so the trip to the office belonged to the question
about its name, and the model was told nothing was under way for the tour while it was driving. It called
`check_navigation` to find out, and then twenty times in a row on the next trip.

The cost is one short call, with nothing spoken, each time the robot comes to rest after using a tool. It is
not a call per step. What it does not catch: a job that stalls while some other tool is still running (a
trip, a long wait) is only asked about when that tool ends.

**Nothing to add leaves no trace.** When the model is asked about its tools (a trip has started, a look is
still running) and answers only `say_nothing`, that reply is not kept in the log. Kept, a row of them taught
the model that tool news is answered with silence, and it said nothing when the trip arrived (the third
rehearsal). A `say_nothing` in answer to a person's words is kept: see "Who the words are for".

**One call at a time, and the person does not wait for it.** If the person speaks while a call to the model is
in flight and that call has produced nothing yet (no sentence, no tool call), it is cancelled and the model is
asked again with the new words in the log. Luna's first word was seen taking 3.2 s in a bad moment; an aside
being judged must not hold up a real request for that long. A call that has already begun to speak or act
finishes, which takes about a second, and then the new words are judged.

**Which words a reply answers.** Every reply carries `heard_at`: the time of the newest words of the person (or
timer) in what it was shown for the first time, or, when it was asked only because of a result, the `heard_at`
of the call that result belongs to. Its calls and its sentences carry the same time. This one number says what a
stop forbids (see Wheels) and whose speech gives way (see Mouth).

**Limits.** `max_steps` and `max_minutes` from the dashboard bound the work done for one thing the person said:
calls to the model, and minutes, with the same `heard_at`. The minutes start again each time a trip of that
request ends, as they did in Voice2: a tour of six rooms is not cut short for the time spent driving. The steps
do not start again, so they are what bounds a job in the end. Past either, the model is asked once more with
`tool_choice="none"` and a line saying it has reached the limit and should say where things stand, and then
rests until the person speaks. (Without the line, Luna with its tools switched off says "I can't do that right
now", measured 17 of 24.)

**Two models, one conversation.** Whoever just spoke is waiting for an answer, so words go to the model chosen on
the dashboard (Luna), which is quick. When nobody has just spoken, and the model is asked because a tool ended or
because a job may not be done, the call goes to `JOB_MODEL` (Terra), which is more careful. Both read the same log
and use the same tools, one call at a time. Rehearsed five times each on `a_list_of_things_to_check`, the report
was fully right 5 times with Terra, and never with Luna, at `low` or at `high`. Terra's step took 1.3 s in the
middle case and Luna's 0.8 s. An answer that needs a tool first, like the weather, is a next step too, and so it
is Terra that says it.

**Thinking.** `reasoning.effort` is `low` on every call. The design had it off, for speed, and the review
measured that `low` costs 0.1 to 0.5 s and answered asides it should leave alone (7 of 8, against 0 of 8 with
thinking off, under the prompt of that day). The build chose `low` all the same, because with thinking off a
step that hangs on another ("then dance", owed since two replies ago) was too often dropped or done early, and
that is the robot doing the wrong thing, where an answered aside is the robot saying a sentence too many. Luna
spends next to nothing of it on talk: in the first rehearsal the first sound came 0.84 to 1.08 s after a
sentence was heard. The asides are what the `cross_talk` and `not_for_me` scenes watch.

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
first sentence (or a slow tool's `say`) goes to Flash as soon as it is complete; Flash's first sound is 0.35 s
later. So about **1.7 s from the last word to the first sound** when the first reply speaks, and about 0.4 s
more for each quick tool the model calls first. A slow tool starts when its call arrives, before its words have
been spoken. Voice2's median was 3.2 s.

### Ears

- **One connection for the whole session**, opened as the session starts so that it is warm, and opened again
  if it drops (audio heard meanwhile is kept and sent). **If it will not open**, the ears say so, and the
  conversation stops whatever is under way as it does for "stop", with a result that says why: a robot that
  could not hear "stop" does not go on driving. The network went away for a minute in the twelfth rehearsal
  with a trip under way, and the trip went on with nobody able to stop it by voice. A frame goes to Scribe when the mic is over a floor,
  with the half second before it, and for a second after; then 1.2 s of silence is sent so that Scribe hears
  the end and commits, and nothing more until the mic is over the floor again. The ears remember which frame
  went where, so Scribe's word times can be laid over the mic's levels. The floor (RMS 300 at the board's gain
  of 30, where Voice2 had it) is far under any speech (540 and up in the real recordings) and well over the
  robot's own voice after echo cancelling (21 to 72). I keep it because the room cannot tell me what Scribe
  does with the robot's own faint voice, and the recordings say the floor keeps it out.
- **Commits.** Scribe's own end-of-speech detection commits, as now. Scribe was measured holding quiet words
  forever under motor noise, sending the same partial every second. So: when two partials in a row are the same,
  the ears ask for the commit themselves.
- **How loud.** Scribe sends each word's start and end (`include_timestamps`). The loudness of an utterance is
  the level the mic stayed under for nine tenths of that span. It is called `quiet` below a bar of RMS 1,000 at
  gain 30, or below one and a half times the level of the room, whichever is higher, so that
  motor noise does not make a murmur count as loud. The room's level is the one the mic stayed over for nine
  tenths of the three seconds before the words: motors hum without a break and a voice has gaps, so a sentence
  that follows straight on from another is not measured against the first. This is a hint for the model and for one rule of the mouth.
  It is not a gate: quiet words are heard, logged and judged like any others. The real recordings show loudness
  does not separate speech for the robot from speech that is not ("End session." came in at 540 to 800, like the
  aside), so nothing may depend on it being right.

### Who the words are for

The model decides, in the same call it would answer with. The prompt says it hears a whole room through one
microphone and should answer what is said to it and stay out of what is not, and it has one tool for silence, `say_nothing`, which takes a reason:

- `not_for_me`: the words just heard were not said to it. It carries on as if they had not been said.
- `asked_to_wait`: the person wants it quiet, as after "hang on". What it had not said is dropped.
- `nothing_to_add`: a fragment, or nothing new to say. It carries on.

These were two tools at first (`not_for_me`, and a `say_nothing` that dropped the speech). On the robot the
model called `say_nothing` for a stray "What?" from across the room and cut its own answer short, having been
told nothing of what that silence did. Now the speech is dropped only when the model says it was asked to wait.

Measured with one tool for both: 31 of 34 lines judged right; fragments ("Can you-", "So, I was thinking") left
alone 15 of 15, and the whole request acted on when its second half came, 9 of 9; real requests still answered
after six overheard lines in a row, 24 of 24. One tool could not say what to do with an answer the person had
just stopped, so there are two; the numbers for the pair are under Mouth, rule 3.

A silent call in answer to someone's words stays in the log. Measured: with it kept, the robot later announced
its arrival properly; with it dropped, it took the overheard line as part of the conversation.

A fragment needs no machinery. It is a line in the log; the rest of the sentence is the next line; the model
reads both.

### Words that act without the model

Only **stop**. A stop phrase (the list Voice2 had: "stop", "halt", "freeze", "arrête", and so on, a whole clause
of what was said give or take "Bloop", "please", "okay") halts the wheels, cuts the speech, and cancels every tool
still running and any call to the model in flight. So "Whoa, stop!" and "Stop! You'll hit the chair." halt, and
"Can you stop by the kitchen?" does not. It acts on a partial too, and at any loudness. Then the words
go in the log like any others and the model is asked, so the robot can say "okay". No move in answer to a stop
and nothing else is taken; said with more ("Stop, and go to the kitchen instead"), what was asked for may move
the wheels again. Each tool it ended shows
`{"ok": false, "error": "stopped while it was under way: the person said stop"}`. The result first said only
"the person said stop", and with `stop_moving` then finding nothing to cancel, the model told the person
that a move it had started "didn't start" (16 of 16 on that moment; with the fuller result, cut short 16 of
16).

There is no list for "be quiet" or "wait". The mouth's rule below covers them as fast, and the model answers them.

### Mouth

Sentences are cut from the model's stream as they end, synthesized one ahead, and played in order. The mouth
writes each sentence's sound to the loudspeaker and knows by the clock how much of it has played. To pause it
stops the loudspeaker and keeps the sound that has not played; to resume it plays the rest. (Neither the room's
loudspeaker nor the ReSpeaker driver has a pause; both have "stop now" and "play this".) How many words that is
comes from the share of the sentence's sound that played, so on the real loudspeaker "what was heard" is right
to a word or so, not to a sample.

The rules for being spoken to while speaking:

1. **Sound alone changes nothing.** Only words do. A slammed door, the motors, a television without words the
   robot can make out: the sentence in the air carries on and the next one starts on time. This is the cure for
   problem 5, where any partial held every reply.
2. **An acknowledgement does not stop the speech.** A commit that is only "mm-hmm", "okay", "yeah", "right",
   "uh-huh", "I see" (or French "oui", "d'accord"), arriving while the mouth still has speech to play, neither
   pauses the mouth nor takes it. It goes in the log. (The design dropped these words unseen. But the log is
   what was heard, and "okay" over the end of "Shall I go?" is an answer.) When the mouth is empty the same
   words are treated like any others (measured: acted on 12 of 12).

   Whether the model is asked about it depends on what the mouth still had. Heard in the last sentence, it
   may be an answer to it, and the model is asked once the sentence is out. Heard with more sentences still
   to come, going on is the reply, and the model is not asked: it sees the words the next time something
   else has it asked. It was first asked in both cases, and in the hour-long rehearsal a "Mm-hmm" in the
   second of eight sentences got the last six told again in nearly the same words. Put to Luna 16 times, that
   moment got more talk 13 times and silence 3. A model that is asked for a reply mostly gives one.

   The log keeps the order things sounded in. When words are heard and the mouth talks on, the sentences it
   has not yet begun are moved behind those words in the log, as a reply of their own. Left ahead of them,
   which is how it was first built, a "Mm-hmm" in the second sentence of a long answer read as a yes to the
   offer the answer ended on: the robot went on unasked 12 times in 16, and 1 in 16 with the order right (the
   twenty-second rehearsal). Two limits. A model call that is still writing when the words are heard and has
   nothing waiting in the mouth keeps its later sentences ahead of them. And a reply cut in two counts as two
   of the request's steps.
3. **Loud words that are not an acknowledgement make the mouth wait.** When a partial or a commit is loud and is
   not an acknowledgement, the sentence in the air pauses where it is and no new one starts. The wait lasts
   while the person goes on talking (each new partial renews it) and until the model has answered their words.
   Then one of three things happens:
   - **The answer has words.** The paused sentence is cut there, what was queued behind it is dropped, and the
     answer is spoken.
   - **The answer is `say_nothing`, as `not_for_me` or `nothing_to_add`, or nothing at all.** The speech picks up where it paused and nothing is lost. So does it when
     the model starts tools in answer and they finish without a word.
   - **The answer is `say_nothing` as `asked_to_wait`, or `end_session`.** The robot stays silent, and what it had
     not said is dropped. This is "Actually, wait." and "Hang on a second.": a person who says that does not
     want the rest of the answer, and a robot that talks on over them is the worst thing it can do here.
     One thing is kept: the few words of a tool that is still running, if none of them has sounded. The
     person who went on talking as a trip started ("…and tell me what you see." "Then come back to the
     kitchen.") has not been told it started, and the model, answering the second sentence with silence, is
     not thinking of the first one's words. Without this the robot drove off without a word (the
     twenty-second rehearsal; a description of `say_nothing` that said what it drops did not change the
     model's choice, 13 silent of 16 against 11).

   Measured, loud words in the middle of an answer, 16 calls each: "Actually, wait." and "Hang on a second."
   `say_nothing` 16 and 16; "Kids, dinner's ready! Come and wash your hands." and "Yeah, hi Mom, no, I can't on
   Friday." `not_for_me` 16 and 16; "Why does it bend?" answered 16. With one tool for both kinds of silence,
   Luna called it for "Actually, wait." 15 times of 16, and the robot talked on (the fifth rehearsal).

   A wait also ends three seconds after the ears last heard anything new, and ten seconds after it began
   whatever is being heard, so steady loud talk in the room cannot hold the robot silent. The ten seconds start
   again when the sentence is committed, for the answer. A tool the model starts in answer, without a word,
   keeps the mouth held until its result has been answered or the ten seconds are over.
4. **Quiet words do not make it wait.** They are judged when the mouth has said what it had.

So "Why?" in the middle of an answer is answered, "wait" is obeyed, and "mm-hmm" or an aside across the room
does not disturb the answer.

Who gives way to whom: when the person says something loud that is more than an acknowledgement, they have
taken the floor. The first words the robot has **in answer to those words** (the reply's `heard_at` is theirs)
replace whatever speech has not sounded. Every other reply (to a result, to a timer) is asked for only when the
mouth is done, so it follows what was being said. Nothing is said twice, because nothing is in two queues, and
nothing is lost unseen, because what was dropped was shown to the model as not yet said.

### Wheels

One piece of wheel work runs at a time. The four wheel tools (`move`, `turn`, `drive`, `navigate_to`) each take
`when`:

- `now` ends whatever the wheels are doing, which is told it was cancelled, and starts at once. This
  is "Go to the kitchen… no, the office" (measured: `navigate_to(now)` 5 of 5).
- `after` waits for the wheel work before it to finish, and is not run if that failed, was stopped or was
  replaced; it is told which. This is "go forward, then turn left" and "dance when you get there", whether the
  second step is written in the same reply, after the first one's result, or in the middle of a chat.

The first version let the time of the words decide: a call answering newer words took the wheels. A reviewer
showed that a chat during a move then turns the next step into a takeover, and a probe found it (the owed turn
sent in the reply to "How are you doing?", 2 of 5). Only the model knows whether a step replaces or follows, so
it says so.

- **Stop.** `halt(at)` records `stopped_at` and sends the stop to both receivers. A call may move only if its
  `heard_at` is after the last stop, and the motion service and the nav node apply the same test themselves, so
  a call already on its way is refused there. A stop heard from the person halts at the moment it is acted on.
  So after a stop only words heard after it can move the robot: a result arriving later carries the time of the
  words that began that work, and the step that would follow it is refused, however much talk came between.
  This is Voice2's rule, kept, and `tests/test_stop_ordering.py` asks its seven questions of this `Wheels`.

A trip is a tool call like any other: `navigate_to` returns when the trip is over, which it learns by asking
the navigation twice a second. If the trip is refused, the
result says so at once, the model is asked, and it tells the person. "Go to the kitchen, then dance" needs
nothing special: the arrival is a result, the model is asked, and it dances. If the trip failed, the result says
so and the model sees there is nothing to dance about.

### Telling the truth about what it did

Words about an action come in two places: before it, in the call's own `say`, and after it, in the reply that
has the result in front of it. A refused dance was measured being reported as refused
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

Everything talks to the conversation through one queue of events (`partial`, `commit`, `reply_ended`,
`tool_ended`), and ten times a second it looks at the clock: for a wait that has run out, a timer that is due,
a mouth that has emptied. The conversation is the only writer of the log. There are no locks.

## The tools

General ones only, each a plain function, listed in one table with its schema:

`say_nothing`, `end_session`, `move`, `turn`, `drive`, `stop_moving`, `navigate_to`,
`check_navigation`, `create_place`, `where_am_i`, `check_distances`, `check_health`, `look`, `move_head`,
`move_eyes`, `set_expression`, `inspect_speaker_direction`, `search_web`, `wait`, `set_timer`, `cancel_timer`,
`add_note`, `remove_note`, `update_todos`. Twenty-five. The first three change the conversation itself and are
done by it as they are called; the rest are functions in `tools.py`.

- Voice2's `start_job` is gone: it was a way to speak, and the model can speak. `cancel_navigation` is gone too:
  `stop_moving` ends a trip as it ends a move.
- The six tools that take time, `end_session` and `set_expression` carry `say`. With `set_expression` it is the
  answer itself: asked for a face and words apart, Luna often gave only the face, and the words came one model
  call later. The four that turn the wheels carry `when`.
- `search_web(query)` is a function. It makes its own call to Luna with the provider's web search and returns a
  short answer. Declaring the hosted search in the main tool list made every call about 0.3 s slower and blocked
  the reply while it ran (measured by Voice2's builders: first words 1.72 s against 0.53 s).
- A picture goes in the log after the result of the tool that took it, and its caption starts with its ID#:
  "Picture ID# 7." Only the two newest pictures are sent as pictures; of an older one the model is sent the caption,
  with "[Stored. Retrieve this picture with show_pictures(7)]" after it.
  The caption also says which way the head pointed and where on the map the robot stood.
  The voice service keeps every picture by ID#, for as long as it keeps the log, and
  `show_pictures(picture_ids)` puts the ones the model names back in view for its next three replies.
- `move`, `turn` and `move_head` each come back with a picture too, taken once the motion is over. Before, the
  model was asked half a second after the motion began, called `look` then, and got a picture from the middle
  of it: 15 of the 26 pictures in one real floor search were taken while the head or the body still moved.
- A tool description says what the tool does and what it returns. When to use it is the model's business.
- Adding an ability is adding a function and a row. It joins the cached prefix, so it costs little; like
  everything the model is sent it costs time, about a hundredth of a second per thousand tokens. The 25
  tools are about 2,300 tokens.

The body: `set_expression` takes its seconds and goes back to neutral by itself. The head faces the person from
the wake word on (`gaze.py`); `move_head` wins for its seconds, then the head looks back. While something asked
for is in flight the head does not look back at all: it stays where the model last moved it, so the camera
still points there after the next turn. In the same floor search the head had gone back up to the person for 5
of the 26 pictures.

## The prompt

Short, and about the situation, not about bugs. In substance:

- Who it is and that its words are spoken aloud: short sentences, numbers as words, no markup. A few sentences
  at a time; asked for a lot, about a hundred words and an offer to go on (unprompted, a "long story" was three
  to six minutes of speech). The personality.
- It hears the whole room through one microphone as a transcript: the person talking to it, people talking to
  each other, the television, half-words. Each line says when it was heard and whether it was quiet. Do as
  anyone in a room does: answer what is said to you, and stay out of what is not. With nothing to say back it
  calls `say_nothing` with the reason: `not_for_me`, `asked_to_wait`, or `nothing_to_add` for a fragment.
- It is asked each time something new happens: someone speaks, a tool starts or finishes, a timer goes off.
  Reply to what is new; a question always gets an answer, even one just given; what was said is not said
  again, and with nothing new to say, `say_nothing`.
- Tools are how it acts. A tool that takes time has a few words spoken as it starts, shows as still running,
  and you are told when it finishes. The person has not been told, so say how it went. (It said "then say
  how it went", and an arrival that came while the robot was answering something else went unsaid 11 times in
  32. Saying why, that only the model has been told, made it 3 or 4 in 32.)
- Call `end_session` with the goodbye only when the person says goodbye or tells you to end the
  conversation. (It said "when the person is done with you", and "Stop talking." and "Okay, that's enough.
  Thanks." ended the session more often than not. The tool's description now says what ending costs: the robot
  stops listening until its wake word. In a real evening's log "that's enough, thanks" still ends it about one
  time in three, whatever the wording: see "A goodbye taken back" below.)

It does not ask for words before a tool call: the `say` argument does that. The whole of it is
`config/voice3_system_prompt.md`, seven short paragraphs, and it went through eighteen wordings, each tried on
single questions to Luna before a scene was spent on it (`6 - rehearsals.md`).

## The session's edges

- **Waking.** The service hears the wake word, plays its chime and starts a session. The audio around the wake
  word goes to Scribe first, and the ears are open before anything else is done. If the last session ended less
  than ten minutes ago the log carries on, with a line saying the robot slept and was woken, by the person or
  by a timer.
- **Ending when asked.** The model calls `end_session` with its goodbye. The goodbye is said to its end, and
  three seconds after it (`LEAVING_SECS`) the session is over. The dashboard's end button ends it at once.
  Every ending halts the wheels, except the idle one, and sends the face back to neutral.
- **A goodbye taken back.** If the person says something aloud before those three seconds are out, or is
  part-way through a sentence when they run out, the session carries on. The `end_session` call then shows
  `{"ok": false, "reason": "the person went on talking, so the conversation carries on"}` and the model is
  asked about what they said. Quiet words do not take a goodbye back. This is here because the model takes
  "Okay, that's enough. Thanks." for leave-taking about one time in three and no wording stopped it (run 21
  in `6 - rehearsals.md`); between people a goodbye is not final either until the other has let it be.
- **Ending by itself.** After `session_idle_secs` in which the robot neither spoke nor had a tool running.
  Lines it left alone do not count, so a television cannot keep a session open, and a trip under way does keep
  it open. It never ends in the middle of someone's sentence, loud or quiet, or of an answer being thought of.
- **Timers** belong to the service and outlive a session. One going off is a line in the log, or wakes the
  robot. One that comes due during the goodbye wakes the robot again when the goodbye is over.

## Minute twenty against minute one

What grows is the log. Speech is about 150 tokens a minute; with tool traffic and left-alone lines I expect 300
to 500. So at minute twenty a call carries the prompt and tools (about 2,500 tokens) plus 6,000 to 10,000 of log,
nearly all of it read from cache at a tenth of the price: about $0.0002 a call against $0.00005 at minute one.
Voice2 re-sent about 6,000 tokens uncached on every call and spent $0.19 on its 17-minute scene; I expect under
$0.05 for a scene of that length.

Latency does move. I designed for "the cached prefix is the same bytes, so latency should not move", and that
was wrong. The same question put to Luna ten times behind logs of five lengths, every one of them cached:

| log, tokens | first piece, median |
|---|---|
| 4,381 | 0.50 s |
| 12,365 | 0.66 s |
| 20,891 | 0.75 s |
| 37,943 | 1.02 s |
| 72,047 | 1.33 s |

About a hundredth of a second for every thousand tokens. The fifteen-minute scene showed the same slope in the
room: 0.59 s in its first five minutes, 0.80 s in its last five, with the log at 11,000 tokens. An hour at
that pace would answer twice as slowly as it began.

So the log of one sitting is bounded. When what the model is sent passes 40,000 letters (about 13,000 tokens,
of which the prompt and the tools are 3,900), the conversation waits for a quiet moment (nobody talking,
nothing being said or thought, no tool running) and has Luna write notes on the older half of the log: from
just after the opening line up to where the person next spoke past the halfway mark. That is one more call,
without tools, counted in `usage` like any other. When the notes come back they take the place of that half,
as one line: `Earlier in this conversation, as you noted it down: …`. The conversation goes on meanwhile; if
the call fails the log stays whole and it is tried again after the next reply. The next fold takes the old
notes in with the rest, so the notes stay short and the oldest things in them get thinner each time. What
that costs in memory: what the notes leave out is gone. The model's own notes file (`remember`) is not
touched by any of this and is still how a name or a place survives for good.

The price of a fold: about 4,000 tokens in and 1,000 out for the notes, and one call after it that misses the
cache from the notes on. In return a call stays between about 11,000 and 14,000 tokens however long the
sitting is. One old line still changes without a fold: a slow tool's output, once, after the model has
answered its ending; the call after that misses the cache from there on.

On the robot a session ends after ten quiet seconds and the log is dropped ten minutes after that, so only a
sitting without a ten-minute break gets this far: about ninety-five things said to the robot, which is
twenty minutes of steady talk. The fifteen-minute scene ends at 33,000 letters and does not fold.

The hour-long scene folded once, at its fifty-third minute, with the log at 42,420 letters. The notes were
back in 5.8 s and cost half a cent; the person was talking by then and was answered from the unfolded log,
1.2 s after they finished. The log after it was 28,400 letters, about 11,000 tokens a call. First pieces,
by block of talk: 0.61 s at the start, 0.77 s at minute thirty, 1.01 s in the block the fold fell in, 0.93 s
after it. So the fold holds an hour near one second; it does not give back the first minute's 0.6. Asked
afterwards, the robot had the name, the supper, where the keys are, a hockey score, who was coming and when,
and each of its trips with how it ended. It did not have the first thing it was asked that evening.

A model call whose stream sends nothing for 8 s has failed, and is asked again once like any failed call.
The hour had one call that sent its first piece after 19.7 s, at the second question of the evening; the
slowest first piece in thirty runs besides that one was 5.65 s.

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
- **Asking for a few words before a tool call in the prompt.** Voice2 did, the brief says it failed, and it
  failed here: 10 replies in 64 had words beside the call, none of them a search. Asking the model a second time
  with its tools switched off, so that it must speak, got "I can't check the forecast right now" (17 of 24). So
  the words are an argument of the slow tools.
- **Phrase lists for more than stop and acknowledgements.** Lists are fast and blind. Stop earns one because
  wheels must stop at once; acknowledgements earn one because asking the model costs the pause it would decide
  about. Everything else the model reads, with one exception added later, from Voice4: a commit in which no
  word was finished or meant ("S-", "Uh- And-", "Um.") is dropped before the log. Nothing was said, and shown
  to the model it is one more line to answer or to misread. A sentence cut short ("Go to the kit-") and a
  sentence left hanging ("Can you...") still go to the model. Of the 99 different lines the robot had heard
  when this was added, the rule drops two: "Uh-" and "And-".
- **A filter that drops a repeated sentence.** A patch over the cause. The brief forbids it and the design does
  not need it.

## What can still go wrong, said now

1. **A television, or two people talking steadily.** Every sentence Scribe commits costs one cheap call that ends
   in `say_nothing`, about one a second at worst. The robot stays usable (no rule waits for quiet, and a real
   request cancels a judging call that has not begun to answer). If the talk is as loud as a person beside the
   robot, rule 3 makes the robot's speech halting: it waits, is told to carry on, and waits again at the next
   sentence. Untestable in the room beyond a few `aside` lines.
2. **Short words over the robot.** "Why?" has no partial, so the robot talks on until the commit, about 0.8 s
   after the word, and only then waits and answers. A person would stop sooner.
3. **The loudness hint on the real mic.** A guess at one gain in one room. If it is wrong the robot either waits
   for an aside or talks on over an interruption for a second longer. Neither loses a request.
4. **The model's judgement is not steady.** Everything about who is being spoken to, and whether an interruption
   needs an answer, is one call with little thinking. The probes are 4 to 34 calls each and moved a lot with small
   changes of wording. Rehearsals will show misses; the honest fix is wording and evidence, never a rule per miss.
5. **Several short replies in place of one.** A request that needs a quick tool first costs 0.4 s per step
   before the first word. Telling the saved places at the start of a session removes the commonest one.
6. **A trip that is accepted and then held** (the lidar starting, the position not yet known) shows as still
   running while the robot has said "On my way" and stands still. `check_navigation` gives the reason when the
   person asks. The room's trips leave at once, so rehearsal cannot show this.
7. **The robot's own voice.** The floor rests on three recordings. If the echo canceller does worse in another
   room, the robot will hear itself, as quiet lines it should leave alone.

## Where this lives in the repository

`src/voice3/` and `src/robot_voice3.py`, with `src/voice2/`, `src/robot_voice2.py` and the tests of Voice2's
insides removed once Voice3 passes its own, so that one engine remains. `systemd/robot-voice.service`,
`pyproject.toml`, `scripts/redeploy-robot.sh` and the rehearsal room's imports are repointed. The settings
keep their file on the robot, so the dashboard's settings and the notes survive the change.
