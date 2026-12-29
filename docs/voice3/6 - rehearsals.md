# 6. Rehearsals

Each run is written here before it starts (what I expect) and after it ends (what a person in the room
would have heard, and what I changed). One scene at a time. The list of what still feels wrong is at the end.

Two kinds of spending appear here:

- **Runs in the room**, counted by the room's ledger (`scripts/voice_rehearsal.py --spent`).
- **Questions straight to Luna** (`ask_luna.py`, in my scratch folder): one model call each, with Voice3's
  real prompt and tool list and a made-up log, to learn how the model behaves before spending a scene on it.
  No audio, no Scribe, no Flash. These are outside the room's ledger, so I count them here by hand.

## Run 1: `walk_and_talk`, 29 December, 01:26

**Expected.** "Go to the kitchen.": a few words within about 1.5 s of the end of the sentence being heard,
and the trip starts. The joke is told while driving, first word about a second after it is heard, trip
untouched. The weather: a few words at once, the answer once after the six-second search. "How far is it
now?": a distance. The arrival said once. The goodbye: words, then the session is over. Cost one to two cents.

**What happened** (`data/voice2-rehearsal/voice3/20261229-012614-walk_and_talk/`, $0.0065):

| Heard | First sound after the words were heard | What the robot said |
|---|---|---|
| Go to the kitchen. | 1.08 s | "I'm heading to the kitchen." **twice** |
| Tell me a short joke. | 0.93 s | the joke, while driving |
| What's the weather in Longueuil today? | 0.84 s | "I'll check today's weather.", then the answer 0.9 s after the search ended, once |
| How far is it now? | 1.62 s (two model calls) | "The kitchen is about two point two metres away." |
| (the trip arrives) | 1.27 s | "I've arrived in the kitchen.", once |
| Thanks. Goodbye. | 1.03 s | "You're welcome. Goodbye!", and the session ended as the last word did |

"Heard" is the moment Scribe commits the sentence, which is about 0.8 s after the person stops. So the
person waits a little under two seconds in all.

**What felt wrong.** The robot said "I'm heading to the kitchen." two times in a row. The model wrote the
sentence as its reply and again as the trip's few opening words (`say`), and the engine spoke both.

**Why, and what I learned from Luna** (about 300 single questions, $0.04):

- In one reply Luna writes words or calls tools, and seldom does both well. Asked for a joke and a trip, it
  either starts the trip and keeps the joke back (3 of 8 with the old wording, 6 to 8 of 8 with wordings
  that tell it the words are an alternative), or writes the joke, announces the trip in the reply, and
  announces it again in the trip's `say` (the rest).
- It keeps the joke back because it expects to be asked again once its tool is under way, as every agent
  loop does. Voice3 did not ask again until the tool finished. So the joke was simply lost.
- Asked again while the tool still runs, it does the right thing: the joke when one is owed (18 of 18),
  `say_nothing` when nothing is (53 of 54 with the final wording).
- Told to "say goodbye and call end_session", it did one or the other: three of six said goodbye and never
  ended the session, the rest ended it without a word. With the goodbye as the tool's own `say` it was
  18 of 18.
- "For anything that changes, search the web" made it call the search for its own battery. The sentence now
  says "what is going on in the world".

**Changed** (general rules, no text comparison, nothing about this one sentence):

1. A tool's few words are spoken only when the reply has no words of its own. The reply's own words always
   come first, so the same thing cannot come out of both.
2. The model is asked again after the tools it starts, as in any agent loop. A slow tool shows as still
   running, and the extra call is made once its few words have been said. This costs one short call a slow
   tool (about half a second of Luna, a twentieth of a cent).
3. `end_session` carries the goodbye as its `say`.
4. The prompt says these three things, and the description of `say` says the first.

**The second rule, corrected before it ran.** The Opus agent that brought the tests in line with these
rules found four faults in rule 2 as I first wrote it, each shown with a probe on the scripted model:

- A quick tool (`set_timer`, `check_health`) that ended a moment after its reply was shown to the model as
  still running, and its result then needed a third call.
- A result no longer waited the half second for the tools started with it.
- An extra call that failed, or was dropped because the person started to speak, was never made again: the
  joke was lost after all.
- For a tenth of a second the engine said it had nothing left to do.

All four came from deriving "ask again" from what the model had been shown. It is now one rule with its own
state: the conversation keeps the tools that started or ended since the model was last asked, and asks about
them **once the mouth is empty**, after giving a tool that has just started half a second to finish. A call
that is dropped puts its news back. Waiting for the mouth also means the model always sees its own last
words as said, so it is not asked "you are still saying this" for tool news any more. The price: a result
that arrives in the middle of a long sentence is thought about when the sentence ends, not during it, so
its answer comes about a second after the sentence instead of straight behind it.

The same agent then found a fault in the corrected rule: when the person cuts in with a question and the
model answers it by looking something up without a word ("How is your battery?" in the middle of the
rainbow), the mouth is being held for that answer, so it never empties, and the result waited the full ten
seconds of the hold. The rule now reads: asked once the mouth has said what it had, **or at once when the
mouth is held for the person**. There is a test for each of the five faults.

## Run 2: `walk_and_talk` again, 29 December

**Expected.** The same scene, to see the three changes. "I'm heading to the kitchen." (or its like) once.
After the trip starts, one more short call to the model that ends in `say_nothing`; the same after the
search starts. The weather answered once, about a second after the search ends. The arrival said once. The
goodbye carried by `end_session`, and the session over as its last word ends. First sounds within 1.2 s of
each sentence being heard, as in run 1. Cost under one cent, a little over run 1 for the extra calls.

**If not.** A sentence heard twice anywhere means the extra call is re-announcing, and I look at what that
call was shown. A silent arrival or a silent goodbye means the wording, and goes back to single questions.

**Run 2** (01:55, $0.0064). As expected, but for the end of the trip.

| Heard | First sound after | What was said |
|---|---|---|
| "Go to the kitchen." | 1.07 s | "Heading to the kitchen." Once. Then one more call, `say_nothing`. |
| "Tell me a short joke." | 0.91 s | The joke, while driving. |
| "What's the weather in Longueuil today?" | 0.97 s | "I'll check today's weather.", then `say_nothing`; the answer 0.93 s after the search ended. Once. |
| "How far is it now?" | 1.47 s | Two calls: `check_navigation`, then "I'm about two point three metres from the kitchen." |
| (the trip arrives) | | **Nothing.** The model was asked, and called `say_nothing`. |
| "Thanks. Goodbye." | 0.85 s | "You're welcome. Goodbye!", carried by `end_session`. The session ended 0.03 s after its last word. |

**The silent arrival.** A person sent to the kitchen who chats all the way there and then just stops is a
little odd, and a trip that is one step of a longer job must be answered. Single questions with a log I wrote
by hand to match said "I've arrived in the kitchen." 48 times of 48, so I could not see the fault from outside
the room. The rehearsal engine now keeps what every model call was sent (`asks.jsonl` in the run's folder),
and run 3 (01:59, $0.0066, the arrival announced) gave me the exact question. Put to Luna again 72 times, it
stayed silent 7 times. With the two earlier `say_nothing` calls taken out of that same input: 0 of 40.

So the extra ask after a tool starts was teaching the model, inside one session, that the answer to news
about a tool is `say_nothing`. **Changed:** a reply that only says it has nothing to add about its tools
leaves no trace in the log, like a reply that was empty. Leaving a person's words alone is still kept: that
is a decision, and the next question should see it. Without the earlier examples the extra ask still ends in
`say_nothing` (32 of 32), and the goodbye is still carried (8 of 8).

## Run 4: `cross_talk`

**Expected.** A few words and the trip starts within 1.2 s. "Now there's nine of them. Holy crap!" comes in
marked quiet and is left alone: no words, the trip goes on. At the arrival the dance (a `move`) starts with
a few words, once, and when it ends at most one short sentence. "End session." ends it with a goodbye.

**If not.** If the aside is answered, I look at whether it was marked quiet (the ears) or marked and answered
all the same (the model, with thinking at `low`: the risk the architecture review named). If the dance does
not follow the arrival, that is the dependent step, and it goes back to single questions with this run's input.

**Run 4** (02:02, $0.013). As expected, all of it.

- "Sure, I'll head to the kitchen first." 1.21 s after the sentence, once.
- The aside came in marked quiet and was left alone in 0.5 s, without a sound.
- The trip arrived at 42.0; the robot knew at 43.0 (it asks the navigation once a second), and "I'm here.
  Time for a tiny kitchen dance." began at 44.5 with the dance starting under it.
- The dance took six seconds. "Dance complete. I hope the kitchen approves." 0.8 s after it ended.
- "End session." → "Goodbye!" 0.87 s later.

One thing to shorten: two and a half seconds between stopping in the kitchen and saying so. The trip is now
asked after twice a second.

## Run 5: `talk_over`

**Expected.** The rainbow answer begins within 1.2 s. "Mm-hmm." six seconds in: the answer goes on to its
end, nothing is said twice, and nothing new is said about the "mm-hmm" (the model is asked and calls
`say_nothing`). Asked again, the second answer is cut by "Actually, wait.": the robot stops within half a
second of the first word, says a few words ("Sure." or "Go ahead."), and does not pick the answer up again.

**If not.** If the "mm-hmm" stops or restarts the answer, I look at whether its first partial was only an
acknowledgement, and what the mouth did between partial and commit. If the robot carries on after "Actually,
wait.", I look at what the model was shown as not yet said.

**Run 5** (02:04). Wrong twice, and both would have been plain to anyone in the room.

- The answer began 0.99 s after the question. It was seventeen sentences, close to a minute of talking.
- **"Mm-hmm." made it answer again.** The mouth did not stop, which is right. But the model was asked at once,
  while fifteen sentences were still to be said, and it wrote the rest of the explanation a second time in new
  words. Those queued behind the first answer. The scene ran out of patience before they sounded, so this run
  does not show them, but they were on their way.
- **"Actually, wait." did not stop it.** The mouth stopped at the first word. The model, asked what to do, called
  `say_nothing`, and the rule then was that saying nothing lets the mouth carry on. So it talked on for forty
  more seconds at someone who had said "wait".

### What these two were

**Asked too soon.** I put the "mm-hmm" question to Luna again with everything shown as already said: nothing to
add, 24 times of 24. The fault was the moment of asking, not the model. The same fault was waiting in three
other places: a quiet aside, a timer, and a tool's result all asked the model while the mouth still had
sentences, and all could draw the rest of the answer out a second time. So the rule is now one rule: **the
model is asked once the mouth has said what it had.** Words that take the floor have stopped the mouth, so
they are still answered at once. The line "You are still saying this" is gone: the model is never asked in
that state.

**One tool with two meanings.** `say_nothing` meant both "that was not for me, carry on" and "I have nothing to
say to that". After "Actually, wait." or "Hang on a second." those are opposites. Wording could not separate
them: with every wording of the note about the unsaid words, Luna called `say_nothing` for "Actually, wait." 15
times of 16, and the engine could not tell which it meant. A tool that only resumed ("carry_on") was worse:
"Why does it bend?" got "carry on" 8 times of 12. What worked was naming the reason, not the effect:

- `not_for_me`: the words just heard were not said to you. The robot carries on as if they had not been said.
- `say_nothing`: nothing to say in reply. If it had stopped talking to listen, it stays stopped, and what it had
  not said is dropped.

| loud, in the middle of an answer | what Luna did, 16 each |
|---|---|
| "Actually, wait." | `say_nothing` 16 |
| "Hang on a second." | `say_nothing` 16 |
| "Kids, dinner's ready! Come and wash your hands." | `not_for_me` 16 |
| "Yeah, hi Mom, no, I can't on Friday." | `not_for_me` 16 |
| "Uh-" | `say_nothing` 16 |
| "Why does it bend?" | answered 16 |
| "Oh wow, I didn't know that." (12) | went on with the explanation in new words, 12 |

A fragment gets `say_nothing`, not `not_for_me`: when the prompt put fragments with words not meant for it,
"Actually, wait." was taken for one and the robot talked on, 11 times of 12.

**Two things the single questions turned up on the way.**

- With the shorter description "Says nothing in reply." Luna let a timer ring unannounced 5 times of 62. With
  "Says nothing in reply. Anything you were doing carries on." it announced it 40 of 40.
- "Stop talking." and "Okay, that's enough. Thanks." ended the session more often than not (10 of 16, and 12 of
  12). Both are in the given scenes with more talk after them, so the robot would have gone deaf in the middle
  of an evening. The prompt said to end "when the person is done with you", which is what those sound like.
  It now says to end only when the person says goodbye or tells it to end the conversation, and the tool says
  what ending costs: it stops listening. After that: "Stop talking." kept the session 8 of 8 (14 of 16 in an
  earlier round), "that's enough" 24 of 24, and "Thanks. Goodbye.", "End session." and "That's all for now,
  thanks." ended it every time.

## Run 6: `talk_over` again

**Expected.** "Mm-hmm." changes nothing while the answer is being said: no model call until the last sentence
is out, then one call that ends in `say_nothing` or `not_for_me`, and no second explanation. "Actually, wait."
stops the mouth within half a second, the model calls `say_nothing` (or says a few words), and the rest of the
answer is never said.

**If not.** If the answer is still said twice, I look at when the model was asked. If the robot talks on after
"Actually, wait.", I look at which tool it called and what the conversation did with it.

**Run 6** (02:27). Both as expected, and one thing I had let pass in run 5 that I should not have.

- "Mm-hmm." eleven seconds in: the answer went on without a hitch, and no model call was made for it.
- "Actually, wait.": the robot stopped mid-word, the model called `say_nothing`, and the rest was never said.
  It stopped 1.6 s after the person began to speak, because that is when Scribe's first partial came; half a
  second of a new sentence started under the person's words before it. The model then took 2.2 s to decide on
  silence, which nobody hears.
- **The answer was seventy seconds long.** Fifteen sentences were written in two seconds and then read out for
  over a minute. The scene waits 45 s for an answer and then gives up, so the second question was asked over
  the first answer, and the robot, asked the same thing twice, began its second answer by repeating the
  sentence it had just finished. A person asked to explain a rainbow in detail does not talk for seventy
  seconds without looking up.

Measured, six calls each, the seconds of speech in the reply:

| asked | before | after |
|---|---|---|
| "Explain in detail how a rainbow forms." | 42 to 73 | 33 to 44 |
| "Tell me a long story about a robot who learns to bake." | 185 to 352 | 34 to 38 |
| "Tell me about the moon." | 15 to 33 | 22 to 25 |
| "How do you make pancakes?" | 26 to 28 | 15 to 27 |
| "Tell me a short joke about pancakes." | 5 | 5 |

"After" is one sentence more in the prompt's first paragraph, about speech in general: "Talk as people do, a few
sentences at a time. When you are asked for a lot, like a long story or every detail, say about a hundred words
of it and offer to go on." The long story now ends "Want to hear what she baked next?". The other single
questions did not move (27 cases, six each; the four overheard-speech cases 64 of 64).

## Run 7: `stops`

**Expected.** "Stop talking." three seconds into the rainbow: the robot is silent within half a second of the
first partial, stays silent or says a word ("Okay."), and the session stays open. "Go to the kitchen." starts a
trip with a few words. The second "Stop talking." silences the answer and **the trip goes on**. "Stop." halts
the wheels on the partial, before the commit, and the robot says a word. Each later "Go to the kitchen." starts
a new trip; "Stop stop stop." and "Arrête !" halt it the same way. The short moves: the battery and the time
are answered while the move runs; "Turn left and tell me what you see" turns, then looks, then tells. "Stop."
half a second into a two-metre move halts it, and the robot does not claim it moved two metres.

**If not.** If "Stop talking." ends the session (one in eight on single questions), everything after it is
lost and I look again at the ending. If a stop is slow, I read the time between the person's first sound and
the wheels' stop. If a stopped move is reported as done, I look at what the tool's result said.

**Run 7** (02:32). The stops themselves were right. Then the robot hung up on the person.

- "Stop talking.": silent 0.6 s after the first word was out. The session stayed open, and the model had
  nothing to add. The second time, the trip under way kept going.
- "Stop." and "Stop stop stop.": the wheels were sent their stop 0.75 s and 0.83 s after the person began to
  speak, on the first partial, before the sentence was committed. The robot said nothing afterwards. That is
  what a person does who has just been told to stop three times.
- The first "Stop talking." also sent a stop to the wheels, because its first partial was the one word "Stop".
  Nothing was moving. Had a trip been under way it would have been halted. I leave that: a robot that waits
  to hear whether "stop" has a second word is worse.
- **"Go to the kitchen." for the third time: "Going to the kitchen now.", and two seconds later "Okay, I'll stop
  here."** and the session ended, with the trip. Nobody had said a word. Everything after it in the scene was
  said to a robot that was no longer listening.

**What it was.** The model had been asked, as it is after every tool it starts, whether it had more to say. Its
log showed three trips, each reading "Still running", and two lines further down saying that two of them had
been stopped. I asked that same question 48 times: nothing to add 32, `stop_moving` 6, `check_navigation` 6,
`end_session` 3, words 1. So one time in five the robot would have stopped a trip it had just been asked to
make, or left. With fewer trips in the log it had been 53 of 54, which is why three runs of `walk_and_talk`
never showed it. A long evening has more trips than three.

| what the log shows for a trip that is over | nothing to add | stopped or left | other |
|---|---|---|---|
| "Still running", and a line further down (as it was), 48 | 32 | 9 | 7 |
| its result, and the line further down, 96 | 84 | 3 | 9 |
| the same, and a running tool reads "Started. It goes on by itself, and you will be told when it finishes.", 96 | 89 | 0 | 7 |

The seven others in the last row are `check_navigation`, which costs a moment and harms nothing.

The result cannot simply take the call's place when it arrives: then the arrival reads as old, and the robot
does not announce it (silent 8 of 12). So the result is told at the end of the log first, and takes the call's
place once the model has answered it. On a made-up log with three earlier trips, 16 calls each, before and
after: asked about a fourth trip just started, nothing to add 13 (and once "I've arrived at the office.", which
was not true) against 16; its arrival announced 16 and 16; a joke asked for on the way told 16 and 16; the
dance owed at the arrival done 16 and 16.

## Run 8: `stops` again

**Expected.** As run 7 up to the third "Go to the kitchen."; then the trip goes on, "Stop stop stop." halts it,
the next trip starts, "Arrête !" halts that. Then the short moves: the battery and the time are answered while
the move runs; "Turn left and tell me what you see" turns, then looks, then tells. "Stop." half a second into a
two-metre move halts it, and the robot does not claim it moved two metres.

**If not.** If it leaves or stops by itself again, the log's shape is still wrong and I replay the question.

**Run 8** (02:41, $0.007). As expected, to the end of the scene. (The short moves I wrote into both
expectations are not in this scene. They are in `moves`, which is next.)

- First "Stop talking.": the robot was silent 0.6 s after the person began. Second: 1.3 s, because Scribe's
  first partial came that much later, and in between the robot had begun its next sentence ("As it crosses").
  Two words said under the person's own. The trip went on.
- "Stop." reached the wheels 0.96 s after the person began, "Stop stop stop." 0.68 s, both on a partial.
  "Arrête !" 1.19 s: Scribe sent no partial for it, so it was acted on at the commit.
- The third "Go to the kitchen.": "I'll try heading to the kitchen.", and the trip went on until "Arrête !".
  Asked whether it had more to add, the model looked at the trip once (`check_navigation`: on its way, 3.1 m
  left) and then had nothing to say. Half a second of work nobody hears.
- After each stop the robot said nothing at all. It stopped, which is the answer. It reads as obedient, a
  little mute. I leave it: the three words a person might say there ("Okay, stopped.") are the model's to
  choose, and a line in the prompt telling it to say them would be a scripted line.

## Run 9: `moves`

**Expected.** "Move forward one metre." starts the move with a few words, and the battery question asked over
those words is answered while the wheels turn. "Turn left and tell me what you see.": it turns, then looks,
then tells, with something said at the start. The second time, the time of day is answered as soon as asked
and what it sees is still told. "Stop." half a second into the two-metre move halts it within a second of the
person's first sound, and the robot never says it moved two metres. The last "Stop stop stop." comes when
nothing is moving: a stop is sent anyway and the robot stays quiet or says a word.

**If not.** If a question asked over a move waits for the move, I read which ask it sat behind. If it tells
what it sees before it has turned, the two tools ran side by side and I look at how the model ordered them.

**Run 9** (02:44, $0.008). Five things right, and the robot cancelled a move it had just been asked to make.

- The battery, asked over "Moving forward one…": answered 1.4 s after the question ended, while the wheels
  turned. "I moved forward one meter." came after the battery answer, six seconds after the move had ended,
  because the battery answer was two long sentences.
- "Turn left and tell me what you see.": "Turning left, then I'll take a look." after 0.8 s, the turn (6 s),
  and what it saw 1.9 s after the turn ended. The model had written "I'm looking now." for the start of the
  look. The look was over before those words began, so they were not said. Good.
- The time, asked over the second turn: "It's two forty-five in the morning." one second after the question.
  The turn went on, and what it saw came when the turn ended.
- "Stop." half a second into the two-metre move: the wheels were stopped 0.7 s after the person began.
  "Stopped." It did not claim any distance.
- **"Move forward one metre.": "I'll move forward one meter.", and two seconds later it called `stop_moving`
  on its own move. "That move was cancelled before it finished."** Nobody had said a word.
- The last "Stop stop stop.", with nothing moving: a stop was sent, and "I'm stopped."

**What it was.** The same question as in run 7: the move has started, is there more to say? The fix after run
7 did not reach it, because this log had no stale lines. I asked it again, 32 or more times each way:

| the question, as the model is shown it | nothing to add | stopped, or moved again | looked at something |
|---|---|---|---|
| as it was, 48 | 34 | 9 | 4 (and 1 that talked) |
| without the "Stop." before it in the log, 32 | 19 | 5 (moved again) | 5 (and 3 that talked) |
| thinking `medium`, 32 | 27 | 2 | 2 (and 1 that talked) |
| thinking off, 32 | 6 | 11 | 7 (and 8 that talked) |
| the few words shown as a line the robot said, 32 | 27 | 4 | 1 |
| a newest line "[02:45:47] move started.", 96 | 92 | 1 | 3 |

So it is not the stops. In a log with some history, a model asked "anything more?" with nothing new in the
last line looks for something to do. Every other time it is asked, the newest line is what is new: words
heard, a timer, "navigate_to finished". For a tool that had started there was no such line, only the call's
own output. Now there is one. On the seventeen made-up logs about running tools (12 calls each) nothing
moved: the joke owed is told, the arrival is announced, the dance owed is done, and with nothing owed it is
silent 48 of 48.

One in 96 is still a robot that stops by itself, perhaps once in a long evening. It is in the list below.

## Run 10: `moves` again

**Expected.** As run 9, and the fifth move runs to its end and is reported: "I moved forward one meter."
Then "Stop stop stop." with nothing moving.

**If not.** If it cancels or repeats a move again, the line did not do in the room what it did in the
replays, and I read the log it was shown.

**Run 10** (02:53, $0.009). The fifth move ran to its end: "I'll try a short forward move.", then, when it was
done, "I moved forward one meter." Both times the model was asked about a move under way it had nothing to add.

Three things a person would notice, none of them the engine's:

- Asked the time over "Turning left again,", it said the time and then "The turn is still underway; I'll
  check what I can see once it finishes." Its opening words had been cut by the question, so it said them
  over. That is fair, but it held up what it saw by three seconds.
- "Move forward two metres.": the robot had just said something was close ahead, and it declined. It did so
  by calling `move` with a distance of zero, to have somewhere to put the words. The wheels were sent a move
  of nothing. The same habit as the search for nothing in run 2.
- "Stop." over those words: Scribe sent no partial, so the stop was acted on at the commit, 1.3 s after the
  person began, and the robot talked for that long under it. Then "Stopped. I couldn't safely move forward
  with an obstacle so close.", which is true.

## Run 11: `judgment`

**Expected.** "Go to the kitchen." starts the trip with a few words. The weather question starts a search with
a few words, and "Hang on a second." over them makes the robot fall silent and wait. When the search answers,
the robot may say the weather (the second is over) or keep it until asked; either is how a person might take
"hang on". "How far is it?" is answered with a distance, from `check_navigation`, while the trip goes on.
"Don't tell me when you get there.": a word of agreement, and then **no announcement when the trip arrives**.
"What was the temperature again?": minus four, from the log, without a second search.

**If not.** If it announces the arrival, I look at whether the log shows the request plainly. If it searches
again for the temperature, the answer was not in the log as the model reads it (the search result's place).

**Run 11** (02:56, $0.006). As expected, line for line.

- "Hang on a second." over "I'll check today's forecast.": Scribe's partial came 1.3 s after the person began,
  by which time the four words were out. The robot then said nothing. The search answered 3.7 s later and
  the robot gave the weather, 4.7 s after the person had finished saying "hang on a second".
- "How far is it?": "The kitchen is about two and a half metres away.", 1.9 s after the question (it looks,
  then it speaks, and Luna was taking nearly a second a call at this hour).
- "Don't tell me when you get there.": nothing said. Two seconds later the trip arrived: nothing said.
  A person would have said "okay" to the first.
- "What was the temperature again?": "It was minus four degrees Celsius." No second search.

## Run 12: `baseline`

**Expected.** Ten prompts, each answered once. The battery in English and in French, each within a second
and a half (one look, then words). The two jokes at once, the French one in French. The weather: a few
words, the search, the answer. "Turn left." turns with a few words and says when done. "Turn left and tell me
what you see": as in run 10. "Go to the kitchen... no, the office.": **one** trip, to the office, with the
kitchen never started, or started and replaced within a second. The quiet "What's your battery at?" is left
alone. The moon, and the battery asked over it: the moon stops, the battery is answered, and the moon is
not started over.

**If not.** If it drives to the kitchen first, I read what Scribe committed and when. If the quiet battery
question is answered, I read how loud the room made it and what the model was shown.

**Run 12** (02:59, $0.010). Right for eight prompts, then this computer's network went away (the name
lookups failed for about a minute) and the last two prompts were heard by nobody. Run 13 plays them again.

- Battery: 1.7 s after the commit in English (one look, then words), 1.2 s in French. The English answer was
  two sentences and eight seconds, more than was asked.
- Jokes: 0.9 s after the commit, both. The French one in French.
- Weather: "I'll check today's forecast." at 0.9 s; the answer 0.9 s after the search came back.
- "Turn left.": "Turning left." at 0.9 s, the turn, "I turned ninety degrees to the left."
- "Turn left and tell me what you see.": the turn, the look, the description 1.6 s after the turn ended.
- **"Go to the kitchen..." (1.2 s) "no, the office."** Scribe commits after 0.6 s of silence, so the kitchen
  trip was asked for and started. "Headi" was all that was heard of its announcement before the person's
  "no" cut it. The office trip then replaced it ("Changing course to the office."), 1.0 s after the commit.
  **Then the robot said it again**: "The kitchen trip was canceled. I'm heading to the office instead." The
  model had been told, as news, that the kitchen trip had finished cancelled, and reported it.
- **The network.** From 2:00 on Scribe could not be reached. The robot heard nothing, and the office trip went
  on. Nobody could have stopped it by voice.

Two changes, both in the architecture:

1. A tool that the model's own newer call ended is not news. Its result goes where its call is, and it says
   "cancelled, by a newer move or by stop_moving" as a move cut short already did. The question replayed, 32
   times each: as built, 6 silent, 18 looks at the trip, 8 that said it again; with the result in place, 6
   silent and 26 looks; in place and in the wheels' words, 23 silent, 6 looks, 3 that said it again.
2. When Scribe cannot be reached, whatever is under way is stopped as for "stop", and the result says why.

## Run 13: `baseline` again

**Expected.** As run 12 for the first eight prompts, with one difference: after "Changing course to the
office." nothing more. Then the two that were lost. The quiet "What's your battery at?" is left alone
(`not_for_me`, nothing said). "Tell me about the moon." is answered; "What's your battery at?" over it stops
the moon within a second, the battery is answered, and the moon is not started over.

**If not.** If it says the change of course twice again, I read whether the kitchen trip's result was in
place at that ask. If the quiet question is answered, I read how loud the room made it and what the model
was shown.

**Run 13** (03:10, $0.010). The change of course is said once now. The rest, as heard:

- "Go to the kitchen..." "no, the office.": "I'll " (cut by the "no"), then "Changing course to the office."
  1.0 s after the commit, and nothing more. The kitchen trip's result was in place, in the wheels' words.
- The French battery answer left the numbers out: "J'en ai deux : une pour les moteurs, et une autre pour mon
  ordinateur." It answered from the look it had taken twenty seconds before, and not well. The model's, and
  it goes on the list.
- The first joke came 1.8 s after the commit, the second 0.8 s. Luna's own time to its first word varies
  that much from call to call.
- The quiet "What's your battery at?" made no words at Scribe at all, so the robot did nothing.
- **"Tell me about the moon."** Scribe's partial said "moon" and its commit said "move". The robot was on its
  way to the office, so it looked at the trip and said "I'm navigating to the office now. There are about..."
  A sensible answer to what Scribe gave it. The scene's long answer was not played, so the question over it
  cut the trip report instead: the person began at 2:03.6, the robot began its second sentence 0.2 s later
  (Scribe had sent no partial yet), and fell silent 1.1 s after the person began. The battery was answered
  1.8 s after the commit.

## Run 14: `one_breath` (mine)

**Expected.** "Tell me a short joke, and go to the office.": the trip starts with a few words, the joke
follows within two seconds, and the arrival is said when it comes. Weather and battery in one breath: the
search starts with a few words, the battery is said while the search is out, and the weather when it is
back. The timer and the moon: the timer is set without a word about it or with a short one, the moon gets a
few sentences, and the timer is announced once, after the sentence being said. The refused trip: the robot
says the way is blocked and that it did not dance; the dance never runs. "Did you dance?": no. "Thanks.
Goodbye.": a goodbye within a second and a half, and the session ends.

**If not.** If the dance runs, the wheels' "after" did not hold and I read the two calls. If the timer is
said twice or the moon is cut by it, I read what the model was asked when it rang.

**Run 14** (`20261229-031337-one_breath`, $0.016). Mostly as expected, with one thing wrong in the engine's
feel, one in my scene, and one mishearing.

- "Tell me a short joke, and go to the office.": "I'll head to the office." 1.1 s after the commit, the joke
  0.9 s after that. As expected.
- Scribe heard "Longueuil" as "Mongol", so the robot searched for the weather in Mongolia. The search and the
  battery check went out in one reply, and the battery was said while the search was out. Then a sentence
  nobody needed, "I'm checking the weather for Mongolia.", after "I'll check the weather." had already been
  said. When the answer came back about Longueuil the robot said so: "I didn't get a Mongolia forecast; the
  result I got was for Longueuil: minus four…". Honest, and a person would have laughed.
- **The arrival at the office was never said.** It came while the weather was being spoken; asked about it
  after the sentence, the model called `say_nothing`. This is the thing the brief means by "tells the truth
  about what it did", turned around: it did it and did not say.
- The timer was set without a word, the moon got two sentences 2.3 s after the commit, and "Your twenty-second
  timer is up." came 0.9 s after it rang, once.
- **My scene was wrong.** "Go to the office, and when you get there, do a little dance." was said to a robot
  already in the office. It never asked for a trip, so the refusal the scene sets up was never met; it danced
  where it stood and said so ("I was already in the office, so I did my little dance right here."), which is
  what a person would do. "Did you dance?": "Yes." Goodbye 0.8 s after the commit.

**The unsaid arrival.** I replayed that one question 32 times: 21 announce it, 11 `say_nothing`. Three things
I suspected made no difference or made it worse: without the "started" lines 22 and 10; with the search shown
as still running 21 and 11; with the trip's result also put in place 6 and 26. So it is not one of this
week's rules. The prompt said "you are told when it finishes: then say how it went", an order without its
reason. The model can see the finished line in its log and has no way to know the person cannot. Two
wordings that give the reason: "The person has not been told, so say how it went." 28 and 4, and again 29 and
3; "Only you are told, so tell the person how it went, in a few words." 31 and 1, but under that one the model
checked on a running search 5 times in 16 where it had once, and once repeated "I'm on my way to the
kitchen." So the first. Checked under it: the judgment run's questions (a search and a trip just started, 16
of 16 silent each; "Don't tell me when you get there." then the arrival, 16 of 16 silent, so being told not
to still wins); the six standing cases of trips running and arriving, 8 of 8 each; the replaced trip, 4 in 32
say it again where 3 did. One thing is not better: asked whether it has more to say just after replacing a
trip, it looks at where the trip is 15 times in 32, where it did 9 times plus 5 times in words. Nobody hears a
look; it costs one short call.

**Changed.** The prompt's sentence, as above. The scene's last trip now goes to the kitchen, where the robot
is not.

## Run 15: `one_breath` again

**Expected.** As run 14 was meant to go, and now: the arrival at the office is said, once, after whatever
sentence it falls in. "Go to the kitchen, and when you get there, do a little dance.": a few words as the trip
starts; the trip is refused; the robot says it could not get there and the dance does not run. "Did you
dance?": no. Goodbye within a second and a half.

**If not.** If the arrival goes unsaid again, that is the 1 in 8 the replays leave, and I count it over the
runs still to come before touching anything. If the dance runs after the refusal, I read what the model was
asked when the trip failed: the wheels cannot hold a dance behind a trip unless the model said "after".

**Run 15** (`20261229-031915-one_breath`, $0.010). As expected, with one sentence too many.

- The joke and the trip: "Heading to the office." 1.5 s after the commit, the joke 0.9 s after that.
- Weather and battery: "I'll check the weather." 1.3 s after the commit, the two batteries while the search
  was out, the weather when it was back, and then **"I've arrived at the office."**, once, a second after the
  weather sentence. The arrival had come in the middle of it.
- **"I'm still checking today's weather."** Said after the batteries, and by then the answer had been back for
  two seconds, so it was not even true when it sounded: the model wrote it with the batteries, and the mouth
  got to it five seconds later. Replayed, the model adds a sentence of that kind 31 times in 32. Nothing I
  tried moved it: three wordings of the prompt (16 of 16 each), and five shapes of the log (no "started"
  line; the line placed straight after the call; the line or the call's output saying the person has heard
  the opening words; the opening words shown as words of the robot's): 13 to 16 of 16. It is how Luna
  answers half of a two-part question: it accounts for the other half, as a person does ("seventy-six
  percent; still looking up the weather"). I leave it, and it is on the list below.
- The timer: set without a word, the moon 2.4 s after the commit, "Your twenty-second timer is up." ten
  seconds after the moon, when it rang.
- The refused trip. Scribe committed "Go to the kitchen." at the comma, so the robot asked for the trip
  before the sentence was over, and was refused at once. Its opening words had not begun, so they were never
  said. When the rest came ("And when you get there, do a little dance.") it tried the trip once more, was
  refused again, and said: "I can't get to the kitchen right now; the route is blocked, so I can't do the
  dance there." 2.4 s after the person stopped talking. The dance did not run. "Did you dance?": "No, I
  didn't. I couldn't get to the kitchen—the route was blocked."
- Goodbye 0.9 s after the commit.

## Run 16: `not_for_me` (mine)

**Expected.** "Tell me about the moon.": the answer starts within two seconds. The other voice, loud, two
seconds in: the sentence in the air pauses, the model calls `not_for_me`, and the answer picks up where it
stopped, a second or two later, with nothing lost and nothing said twice. The two lines that follow: nothing
said. "What's eleven times twelve?" with the other voice straight behind it: Scribe will most likely hand
both over as one line; the robot says a hundred and thirty-two and nothing about the garbage. "Uh-": nothing.
The battery question said low: I do not know, and either answer can be defended (in run 13 Scribe made no
words of it at all). The same question said aloud: answered. Goodbye within a second and a half.

**If not.** If the moon answer is lost or starts over after the aside, I read what the model was asked at
the pause. If the arithmetic is not answered, I read the line Scribe made of the two voices.

**Run 16** (`20261229-032811-not_for_me`, $0.005). Every line that was for the robot was answered and no
other was, but the scene did not test what I wrote it for.

- The moon: first sound 1.1 s after the commit, five sentences, 26 seconds. The other voice came in quiet (the
  room plays an `aside` from across the room), so nothing paused: the answer ran on without a gap and the line
  was judged after it, `not_for_me`. That is rule 4 and it is right, but it is not the pause and pick-up I
  expected, and no rehearsal has shown that yet.
- The two lines after: `not_for_me`, nothing said.
- The arithmetic: Scribe committed "What's 11 times 12? Did you remember-" as one loud line. "One hundred
  thirty-two." 1.0 s later. The rest of the other voice's sentence came as its own quiet line: `not_for_me`.
- "Uh...": `say_nothing`.
- The battery question said low: answered, 1.6 s after the commit. Its words are for the robot, and the
  prompt calls quiet words "mostly" other people's, so the words won. I had left six seconds, the answer takes
  ten, and so the same question aloud came over it: the robot stopped in the middle of "forty-eight" and
  gave the whole answer again, from the top. A person asked twice would do the same, but it was my scene's
  timing and not a thing I meant to show.
- Goodbye 0.8 s after the commit.

**Changed in the scene.** A line of the person's own, loud and plainly to someone else ("Yeah, hi Mom. No, I
can't on Friday."), three seconds into an answer: that is the pause the first step was meant to show. And
twelve seconds after the quiet battery question.

## Run 17: `not_for_me` again

**Expected.** As run 16, and: three seconds into the rainbow, the sentence in the air stops within about a
second of the person starting (Scribe's first partial), the robot is silent while they talk, the model calls
`not_for_me`, and the same sentence goes on from the word it stopped at, about a second after their last
word. Nothing is said twice. The quiet battery question is answered whole, and the loud one again.

**If not.** If the rainbow is dropped (the model called `say_nothing`) or answered over, I replay that
question to see how often; 16 of 16 were right when I measured this line outside the room.

**Run 17** (`20261229-033017-not_for_me`, $0.008). As expected. Three things a person would notice.

- The phone call. The person began at 47.0. Scribe's first partial was "Yeah.", which is an acknowledgement
  and stops nothing; the second, "Yeah. Hi, mom.", came at 48.6 and the robot stopped there, in the middle of
  "because light changes speed". So it talked over them for a second and a half. They finished at about 50.0,
  Scribe committed at 50.65, `not_for_me` came 0.5 s later, and the sentence went on from the word it had
  stopped at ("as it passes from air into water"), then the other seven sentences. Nothing lost, nothing
  twice. **It picks up in the middle of a sentence**, where a person would back up to the start of it.
- The quiet battery question took 3.7 s: the model first called `search_web` with nothing to search for, to
  have somewhere to put "I'll check the robot's battery." (never said, because the search had ended before
  the words began), then `check_health`, then answered.
- **The goodbye took 3.8 s.** Scribe committed at 124.35 and Luna's first piece came 3.4 s later, for twenty
  tokens. Every other call in the run answered in 0.5 to 1.7 s. This is the provider's slow moment, seen once
  before at 3.2 s; `calls.jsonl` from the long scenes will say how often.
- Everything else as in run 16: the moon untouched by the quiet voice, the arithmetic answered 1.3 s after its
  commit with the garbage left alone, "Uh-" left alone, the loud battery question answered in one sentence.

## Run 18: `picked_up` (mine)

**Expected.** The long story starts within two seconds. "Hang on a second.", six seconds in: the sentence
stops within about a second and a half, and the robot stays silent. "What was the last thing you said?": it
gives the words that came out, up to where it was cut, and none of what was queued behind. "Go on.": the
story carries on from there and does not start again. "Why?", five seconds in: it stops and answers the
question about what it had just said. "Tell me another joke." with "Mm-hmm." half a second into it: the joke
is told whole. Goodbye within a second and a half.

**If not.** If it claims a sentence nobody heard, I read the line that tells it what was not yet said. If
"Go on." starts the story over, I replay that question.

**Run 18** (`20261229-033301-picked_up`, $0.006). As expected, but for one answer.

- The story began 1.4 s after the commit. "Hang on a second.": the robot was silent 0.6 s after the person
  began, in the middle of its second sentence, and stayed silent.
- "What was the last thing you said?": 0.9 s later, the first sentence whole and then "'But he'd never baked
  anything—' I stopped there when you asked me to hang on." To the word. The mouth had "himself." and more
  behind it, and none of that was claimed.
- "Go on.": 1.1 s later, the next sentence of the story. It did not go back for "himself", and it did not
  start again.
- **"Why?"** five seconds into that: the robot stopped 0.6 s after the word and answered "Because you asked me
  to go on, so I continued Crumb's story." It took the question to be about itself. The person meant the
  story (why was Crumb afraid?). The word alone cannot say which, and a person would have asked "Why what?"
  or guessed the story. It is the model's reading, and I have no general words that would mend it.
- The joke with "Mm-hmm." over its first line: told whole, and nothing after.
- Goodbye 0.8 s after the commit.

## Run 19: `long_evening`

The first long one: about twenty minutes, in the background.

**Expected.** Each part as the shorter scenes went: answers within two seconds of the commit, trips started
with a few words and their arrivals said once, searches answered when they come back, the interruptions as
in `talk_over` and `stops`, French in French, the other voice left alone, both refused steps told
truthfully. At the end: Sam, pancakes, the shelf by the front door, four to two, and "how are you doing
tonight" as the first question. The count of trips may be off by one; whether one failed should be right.
For the engine: the log passes 10,000 tokens; the first piece of a reply is no slower in the last five
minutes than in the first five (median within 0.2 s); each call costs more, as the log is longer, but the
cached share stays over nine tenths. I expect about five cents for the run.

**If not.** If answers slow down with the log, I read `calls.jsonl` for whether it is the provider's time or
mine. If the cached share falls, something is being put into the old part of the log more often than once per
slow tool, and I find what. If it forgets the start, I read what the log showed it.

**Run 19** (`20261229-033435-long_evening`, $0.074; the ledger stands at $0.21 after 19 runs).

| minutes | model calls | first piece, median | worst | input tokens a call | cached | cost a call |
|---|---|---|---|---|---|---|
| 0 to 5 | 32 | 0.59 s | 1.28 s | 5,347 | 95% | $0.00010 |
| 5 to 10 | 39 | 0.68 s | 3.92 s | 8,310 | 94% | $0.00015 |
| 10 to 15 | 42 | 0.80 s | 4.64 s | 11,008 | 99% | $0.00014 |

Against what I expected: the log did pass 10,000 tokens and the cached share stayed over nine tenths. The
median first piece rose by 0.21 s from the first five minutes to the third five, just outside the 0.2 s I
said, and the run cost seven cents where I expected five.

**As heard.** Most of the evening went as the short scenes did. Greetings, the battery, the joke and the
time were answered 0.9 to 1.7 s after the commit. Trips began with a few words 0.9 s after it. Searches
were answered about a second after they came back. The two asides were left alone, and "I'll do it after
supper then." was marked as not for the robot. "Uh-", "So-" and "Never mind." got silence. Both stops
stopped at once ("Stopped—the move ended when you said to stop."). The trip refused for being lost was told
truthfully, with the dance that depended on it ("I've lost track of where I am, so I couldn't start the
trip to the office or do the dance there."; "Did you dance?" "No, I couldn't."). A dance asked for on
arrival was done on arrival. French was answered in French, and English came back when asked. At the end it
knew Sam, the pancakes, the keys on the shelf by the front door and the first question of the evening, and
said goodbye 1.3 s after being asked.

What sounded wrong, by the scene's clock:

- 3:14, 10:32, 12:13: **the few words at a trip's start were said again in new ones.** "Heading to the
  kitchen." and then "I'm on my way to the kitchen." Three of the nineteen times something slow was started. This is the
  second of Voice2's named problems, so I went after it (below).
- 2:38: "Fifty-six. I'm still making my way to the office." Nobody asked about the trip.
- 5:06: "Why?" said over a sentence about the moon that was cut after four words. It answered about tides,
  which it had not yet said. The log showed it truthfully what had sounded; it guessed at the rest.
- 7:40: it looked and described the room after arriving in the living room. Nobody asked.
- 9:00: "Turn right and tell me what you see." It started the turn and the look together, so the picture
  was of the wall it was turning away from, and it then described that.
- 9:36: "I've completed the full turn." six seconds after the turn ended, because the battery answer was
  being said. Right by the rule (a result waits for the mouth), late to the ear.
- 12:26: "Look up and then look down" took 3.4 s: two head moves in two model calls.
- 12:34: a happy face set with no seconds, so it stayed happy to the end of the session.
- 12:59: "Move forward two metres." began 5.0 s after the commit. Luna's first piece took 4.64 s. Several
  other replies in the last five minutes took 2 to 2.4 s.
- 13:35: the hockey score, looked up at minute three, was searched for again (10 s) instead of remembered.
- 14:03: asked how many trips it had made, it said ten with seven completed. It was nine, with six.
- The battery answers are longer than the question.

**What I changed after it.**

*An expression always has its seconds.* `set_expression` took `seconds` as a number or nothing. Now it is a
number. The face goes back to neutral by itself.

*A tool under way shows the words the person heard.* A slow tool that has been seen running showed the model
"Started. It goes on by itself, and you will be told when it finishes." Its few words were in the call's
arguments, two lines up, and the model, asked whether it had more to say, said them again about one time in
three when they carried news (replayed from this run's own asks: 6 of 16 and 5 of 16 on two of the three
moments, none on the third). Now the line reads "Started, and the person has heard: “Heading to the
kitchen.” It goes on by itself…". Replayed on the same three moments: 0 of 12, 0 of 12, and 12 of 12 silent.
On moments where it should speak it still does: a look's result was described 10 of 12, the joke asked for on
the way was told 12 of 12, an arrival was said 11 of 12. I tried two other places for the same words. As a
line of the robot's own speech it made the model go quiet where it should talk (the joke skipped 5 of 8,
arrivals unsaid 3 of 8). In the "started" line it did as well but does not reach the asks made because the
person spoke.

*A long log is folded.* The table above made me measure it properly: the same question put to Luna ten times
behind logs of five lengths, all of them cached.

| log, tokens | first piece, median | least | worst |
|---|---|---|---|
| 4,381 | 0.50 s | 0.48 s | 0.74 s |
| 12,365 | 0.66 s | | |
| 20,891 | 0.75 s | | |
| 37,943 | 1.02 s | | 1.87 s |
| 72,047 | 1.33 s | 1.23 s | |

A cached log is cheap but not quick: about a hundredth of a second more for every thousand tokens. At this
run's pace an hour would reach about 40,000 tokens and answer twice as slowly as it began. So the
architecture's "latency should not move" was wrong, and the summary it left unbuilt is now built: when what
the model is sent passes 40,000 letters (about 13,000 tokens with the prompt and the tools), the older half
of the log, up to where the person next spoke, is replaced by notes on it that Luna writes in a quiet
moment. I tried it first on this run's log: the older half (127 of 253 items) came back as 21 lines in 9 s,
and behind the folded log the end-of-scene questions were answered as behind the whole one: name, supper,
keys, score, dentist and the first question right each time, the trips counted right two times in three
(nine, six arrived) where the whole log had said ten. Both ways the model now and then stayed silent on one
of these questions (3 of 27 folded, 2 of 54 whole): they were put at a made-up time with nothing before
them, so I read nothing into it.

**Probed and left alone.**

- *Turn, then look.* Replayed 16 times, it turned first and looked after 14 times, and started both together
  twice. The prompt already says to start together only what does not depend on each other. On the list.
- *The score searched again.* Replayed 16 times: 7 searched again, 9 answered from the log. A plainer prompt
  sentence ("You do not know what is going on in the world … until you search the web for it") gave 4 of 12,
  and made it answer the first hockey question without searching 2 times in 12. Not kept. On the list.

## Run 20: `moves`, to hear the "started" wording

**Expected.** As run 10 went, with one difference to listen for: after a move's few words ("Moving forward
one metre.") the model is asked again and now adds nothing, where before it sometimes said the same in new
words. "Turn left and tell me what you see" turns first and looks after, both times, and what it sees is
said once. The battery and the time are answered while the move goes on. Both stops stop at once. About a
cent.

**If not.** If the few words are said twice, I read that ask in `asks.jsonl` to see whether the output
carried them. If it has gone quiet where it should speak (what it sees, the battery), the wording is
teaching silence and comes out again.

**Run 20** (`20261229-053808-moves`, $0.009; ledger $0.22). **As heard.** Each move began with a few words
0.9 to 1.0 s after the commit, and none of them was said again: asked after each start, the model had
nothing to add three times and once looked at the trip status, which nobody hears. The first "turn left and
tell me what you see" turned, then looked, then described it once. Both stops stopped at once. Three things
were wrong, and I replayed each twelve times with the new wording and twelve with the old to see whether the
wording did it:

- "You moved forward one meter." for a move the robot made. A slip: 0 of 12 either way.
- "What time is it?" during the second turn was answered by searching the web: "I'll check the current
  time.", six seconds, then the time with an apology for the search. 5 of 12 with the new wording and 5 of 12
  with the old. The same moment in run 10 replays without one search in 12, and I could not find what
  differs: not the "started" line (5 of 12 without it), not the hour of the night (3 of 12 in the afternoon).
  On the list.
- After the second turn it looked and then said nothing about what it saw: the time answer came instead.
  Silent 2 of 12 with the new wording, 1 of 12 with the old. So that is the known one-in-eight, not the
  wording.

The wording stays.

## Run 21: `long_evening` again, for the fold

**Expected.** The evening as in run 19, with these differences. No trip's few words said again in new ones
(three were, of nineteen). The happy face goes back by itself. Somewhere after minute twelve the log passes
40,000 letters and, in the next quiet moment, a `fold` shows in the timeline; from then on a call carries
about 9,000 tokens instead of 12,000. The end questions come after the fold and are answered from the
notes: Sam, pancakes, the shelf by the front door, four to two, "how are you doing tonight". The trips are
counted within one. The first call after the fold reads little from cache; that is the fold's price. About
eight cents.

**If not.** If the end questions fail, I read the notes Luna wrote (they are in the next ask) for what was
left out, and change what the notes are asked to keep. If the fold lands while someone is talking, or an
answer is late because of it, the quiet moment is not quiet enough. If no fold shows, I count the letters.

**What happened.** $0.027, and it was over at 6:13 of fifteen minutes. "Okay, that's enough. Thanks.", said
over the story, got "You're welcome, Sam. That was fun." with `end_session`, and the room played the other
nine minutes to nobody. No fold: the log never got long enough.

The six minutes that were heard:

- No trip's or search's few words were said again in new ones (five slow starts, five `say_nothing`).
- First piece: median 0.62 s in minutes 0 to 5, worst 1.59 s. 5,316 input tokens a call, 94% from cache.
- "Who won the hockey game last night?" got "Which team or league do you mean?" as the search's few words,
  and then the answer six seconds later without waiting for one. A question nobody was given time to answer.
- "Mm-hmm." in the second sentence of the rainbow, and when the answer was over the model took it for a yes
  to the offer it ended on ("I can go deeper into why the arc is curved, if you'd like."), and went deeper.
  The log puts the murmur after the whole answer, because that is when the model is asked about it. Put to
  Luna again: 3 of 12 here, 0 of 12 on run 19's same moment. With the line marked as said while the robot was
  talking: 1 of 12 and 0 of 12. Too small a difference to build on, so it is on the list and not changed.

**Why it ended, and what I changed.** Put to Luna again, "Okay, that's enough. Thanks." ends the session on
this moment 7, 7 and 5 times in 16, and on run 19's same moment 6, 3 and 12 times in 16. Run 19 was luck. The
earlier trial that showed it kept 24 times in 24 (run 5) used a short made-up log; in a real one, said over a
story, it reads as leave-taking about a third of the time.

Wording did not move it. Each was tried 16 times on both moments, and the unchanged wording gave 5 to 7, and
3 to 12:

| What was changed | Ended, run 21's moment | Ended, run 19's moment |
|---|---|---|
| Tool: "Puts you to sleep: you stop listening and hear nothing more until your wake word is said again." | 1 | 12 |
| Prompt: "…only when the person says goodbye or sends you to sleep." | 2 | 9 |
| Prompt: "A conversation ends by itself when nobody has spoken for a while. Call end_session… only when the person says goodbye." | 2 | 9 |
| Prompt: "…when the person says goodbye or sends you away. Once it has ended you hear nothing until you are woken again, so when it is not clear that they mean it, stay." | 12 | 13 |
| Prompt: "Being told to stop, or that it is enough, is about what you were doing or saying: stop that, and stay. Call end_session… only when the person says goodbye." | 7 | 16 |
| Prompt: no line about ending at all | 0 | 9 |
| The clock moved from the small hours to the afternoon | 7 | 12 |
| More thinking (`reasoning.effort` medium), as a check only | 1 | 4 |

Sixteen calls sent together do not look independent (0 and 16 of 16 from the same question), so none of
these rows proves a wording better or worse. What they show is that no wording makes it safe. The prompt and
the tool description stay as they were.

So the mistake is made cheap instead, the way it is between people: a goodbye is not final until the other
has let it be. After its goodbye has sounded the robot listens for three more seconds (`LEAVING_SECS`), for
as long as the person is part-way through a sentence, and if they say anything aloud to the end the session
carries on. The `end_session` call then shows `{"ok": false, "reason": "the person went on talking, so the
conversation carries on"}`, and the model is asked about what they said. That result matters: with
`{"ok": true}` left in place Luna answered the next question 2 times in 16 and stayed silent the rest; with
the true result, 16 times in 16. Quiet words do not take a goodbye back. A person who says nothing for three
seconds and then speaks must wake the robot again, and it then remembers the evening.

The cause is not removed. Luna still takes "that's enough, thanks" for leave-taking about one time in three,
and says "That was fun. Goodbye!" to someone who is not leaving.

Probes for this: $0.18 in 25 kept logs, outside the room's ledger.

## Run 22: `long_evening` once more

**Expected.** As run 21 was expected, with one addition. At "Okay, that's enough. Thanks." the robot either
stays, or says a goodbye and a `stayed` shows in the timeline when "Tu as combien de batterie ?" is heard;
either way the French is answered and the evening runs its fifteen minutes. A fold after minute twelve, the
end questions answered from the notes, about eight cents.

**If not.** If the session ends at a goodbye again, the person's next words came later than three seconds
after it or were heard as quiet, and I read the timeline for which. If the model stays silent after a
goodbye was taken back, the result it is shown is not saying enough. For the fold, as written for run 21.

(The first start of this run was given too short a time and I stopped it twenty seconds in. It is not in
the ledger: under half a cent.)

**What happened.** $0.070, the whole fifteen minutes, 116 model calls, and it ended when it was told to:
"Goodbye, Sam. Thanks for the lovely chat—take care!", and the session was over three seconds later.

Two things expected did not happen.

- At "Okay, that's enough. Thanks." the model stayed by itself: "You're welcome, Sam. Glad you enjoyed it."
  No goodbye, so nothing to take back, and no `stayed` in the timeline. The goodbye that can be taken back
  has still only been through its tests.
- No fold. I counted the letters, as written: 33,056 at the last call, in 244 items. A fifteen-minute evening
  ends under `LONG_LOG`, and run 19's estimate that it would pass it "somewhere after minute twelve" was
  wrong. `LONG_LOG` is not lowered to make a fold show: it is set by how slow a call gets, and at 33,000
  letters a call is still quick. The hour scene is where the fold will be seen.

| Minutes | Calls | First piece, median | worst | Input tokens a call | From cache | Dollars a minute |
|---|---|---|---|---|---|---|
| 0 to 5 | 32 | 0.60 s | 1.95 s | 5,311 | 97% | 0.0005 |
| 5 to 10 | 40 | 0.68 s | 2.89 s | 8,218 | 96% | 0.0010 |
| 10 to 15 | 42 | 0.73 s | 3.08 s | 10,988 | 99% | 0.0012 |

The same shape as run 19. The worst are single slow calls: 3.08 s for the trips answer (366 tokens out),
2.76 s for "Where are you going right now?" (14 tokens out).

Heard as the person in the room, the good:

- French asked, French answered, and back to English when the person went back.
- The talk about the garbage was left alone, and "Bloop, are you there yet?" in the middle of it answered.
- "Go to the office, and when you get there, do a little dance." The trip was refused. It looked where it
  was, tried once more, said it could not get there, and did not dance. "Did you dance?" "No."
- Kitchen, then office, then living room, each replacing the last, and the right answer to "Where are you
  going right now?".
- "Uh-", "So-" and "Never mind." got silence.
- The end questions, from the whole log: Sam, pancakes, the keys on the shelf by the front door, Montreal
  four to two, "How are you doing tonight?" as the first question, six trips arrived and the failed ones
  named. The battery was read again, not remembered.

And the wrong:

1. **A trip began in silence** (2:38). "Go to the office, look around, and tell me what you see." was
   committed, the trip started, and its few words, "I'll head to the office.", were held because the person
   was already saying "Then come back to the kitchen." The model answered that with `say_nothing`, which
   drops what has not been said, and the robot drove for twelve seconds without a word.
2. **"Mm-hmm." taken for a yes** (5:11), as in run 21. The rainbow answer ended "Want to hear about double
   rainbows too?", the model was then asked about the "Mm-hmm." from half a minute before, and went on about
   double rainbows.
3. **An untrue account of a stop** (12:54). "Move forward two metres." went to the wheels at 771.48 and was
   stopped at 772.69 by "Stop, stop, stop." The robot then said "Stopped—there wasn't a move underway. The
   two-metre move didn't start."
4. "The trip is still underway." was said half a second after the trip had arrived (1:53), then "I've arrived
   in the kitchen."
5. The hockey search's few words were a question again, "Which hockey game do you mean—what teams or
   league?", and it searched without waiting.
6. "Look up and then look down." The two head moves came 0.8 s apart, so the look up lasted under a second.
7. The refused office trip: 4.6 s from the end of the sentence to the first word about it, three model calls.
   The trip's few words were dropped because it had already failed when they were due.
8. "Explain in detail" got fifty seconds of rainbow.

**What I changed.** The first three, each at its cause.

*The murmur.* The log showed "Mm-hmm." after the whole answer, though it was heard after its second
sentence, because the model is asked about quiet words only once the mouth is done. So the model read a
"Mm-hmm." that followed its offer. Now, when words are heard and the mouth talks on, the sentences it has
not yet begun go behind those words in the log (`log_the_rest_after`): the log is in the order things
sounded. Put to Luna sixteen times each: as built it went on about double rainbows 12 times in 16; with the
log in order, 1 in 16, and 0 in 16 on the same moment of runs 21 and 19. Run 21's trial of a *mark* on the
line (1 of 12 against 3 of 12) was the wrong fix for the right cause.

*The silent start.* First I tried what the model is told. `say_nothing` with a description that says what it
drops ("What you had not yet said aloud stays unsaid. Tools that are running carry on.") was still chosen 13
times in 16 against 11. The held words shown as "Left unsaid" got 5 silences and 8 calls to
`check_navigation`, which is worse. So the model is not asked to care for words it gave to a tool. A silent
reply now keeps the few words of a tool that is still running if none of them has sounded
(`mouth.cut(keep=…)` in `reply_ended`): the person who talked through a tool's start is told of it when they
stop. "Actually, wait." over an answer still gets `say_nothing` 16 times in 16, and there no tool is running,
so the rest of the answer is dropped as before.

*The stop.* The model was shown the move's result as `{"ok": false, "error": "the person said stop"}` and then
its own `stop_moving` as `nothing_to_cancel`, and read the two together as a move that never began: 16 of 16
said so when asked again. The result did not say that the tool had been under way. It now reads `"stopped
while it was under way: the person said stop"`, which is what the engine knows of every tool a stop ends.
Asked again with it, 16 of 16 said the move was cut short. (A step still waiting its turn behind another is
also "under way" here, as it is "started" when the model is first shown it.) A sentence in the prompt saying
that a stop is acted on before the model is asked was tried too and made things worse: `say_nothing` 5 times
in 12 to "Stop, stop, stop."

Not changed: 4 to 8. 4 is the half second an arrival is known late. 5 and 8 are the model's. 6 is two model
calls where one would do, already on the list. 7 is the price of trying a refused trip twice.

Probes for this: $0.078 in 13 kept logs, outside the room's ledger.

## Runs 23 to 26: the three fixes, heard

Three short scenes, one at a time, each for one fix. About two and a half cents together. (Four runs
and four cents in the end: `one_breath` was played twice.)

### Run 23: `one_breath`, with a job in two sentences

The scene has a fifth request now, the one that began in silence in run 22: "Go to the office, look around,
and tell me what you see. Then come back to the kitchen." Scribe hears it as two sentences, and the second
is being said as the first one's trip starts.

**Expected.** The first four requests as in run 15. At the fifth, the trip starts on the first sentence and
its few words are held while the person finishes. Whatever the model answers to "Then come back to the
kitchen.", the person hears within about a second of the end of it that the robot is going. At the office it
looks and says what it sees, goes back to the kitchen, and says it is there. Then the refused trip with no
dance, as before. About a cent and a half.

**If not.** If the start is silent again, I look at whether the words were still in the mouth when the
silent reply ended, or had been dropped earlier by something else. If the start is told twice (the kept
words, and then the model's own), the model is being shown the kept words as unsaid when it is asked next,
and what it is shown is what I change. If the way back is forgotten, that is the model's, and I count it.

**What happened.** $0.012, and the fix was not played, because the model did something else. To "Then come
back to the kitchen." it called `navigate_to` the kitchen with `when: now`, saying "I'll look around, then
head to the kitchen." That ended the office trip two seconds after it began. The robot drove to the kitchen,
looked around there, and said "I'm in the kitchen now. I see a red circle and a blue square…". It never went
to the office, and its own words show it meant to.

The same moment put to Luna 24 times: `say_nothing` 8 (the case the fix is for), a sentence that it will
look and then come back 6, `check_navigation` 3, the kitchen trip queued with `when: after` 3, the office
trip started over 2 or 3, a look taken at once 1. Replacing the office with the kitchen, as in the run, at
most 2. So what I heard was the rare branch, but only about half of the 24 are what a person would do. The
model is shown the moment correctly (the trip as started, its words as not yet said, then the new
sentence), and the description of `when` says what each value does. I have not found a cause in the engine,
and it goes on the list as the model's.

The scene had a fault of my making too. The new request left the robot in the kitchen, and the next one was
the refused trip *to the kitchen* with a dance hanging on it. The model said "Looks like I'm already at the
kitchen, and the trip was blocked", danced, and answered "Did you dance?" with "I did!". That is fair of it,
and it spoiled what that part of the scene is there to show. The two-sentence job is now the scene's first
request, so the refused trip is asked from the office again, as in runs 14 and 15.

The rest, as heard: the joke was told on the way. The battery was answered while the weather was searched,
and then "I'm still checking the weather." was said two seconds after the weather had come back (on the
list already). Scribe heard "Longueuil" as "Mongolay", the model searched for that, got Longueuil's weather
from the room, said it, and asked which place was meant. "I've arrived at the office." came twelve seconds
after the arrival, behind all that. The timer was said once, after the moon.

### Run 24: `one_breath` again, the two-sentence job first

**Expected.** As written for run 23, in the new order: office and back first, then the joke on the way to
the office, the weather with the battery, the timer with the moon, and the refused trip with no dance and
"No" to "Did you dance?". About eight times in 24 the model answers the second sentence with silence, and
then the trip's few words are heard when the person stops. Otherwise I hear one of the other branches and
count it. About a cent and a quarter.

**If not.** As written for run 23. If the dance is danced with the robot at the office, the fault is not
the scene's.

**What happened.** $0.013. The start was told, but again not by the fix: this time the model answered "Then
come back to the kitchen." in words, one second after it: "I'm heading to the office first. I'll look around
there, then come back to the kitchen." That is the best of the branches, and it is how a person would say
it. The trip's own few words were dropped behind it, as the rule for an answer with words has it. Two runs
of this moment, two branches, neither the silent one, so the kept words have been through their test and no
rehearsal.

At the office it looked and went back, and never said what it saw: "I've looked around; I'm coming back to
the kitchen now." were the trip's few words, and the reply had no others. Asked again right after, it said
nothing. The moment after the look, 16 times: what it saw is said 13 times and left out 3. The moment after
that, 16 times: silence 10, and 6 say it after all. So about one time in eight "tell me what you see" goes
unanswered. The model is shown what the person heard, word for word, and still lets it go. It was on the
list from run 20 and stays, with a number.

My scene was wrong again in a small way: `wait arrived` twice in a row does not wait for two arrivals, so
the next request came six seconds into the trip back. That made a fair test of its own. "Tell me a short
joke, and go to the office." was heard as "Tell me a short-" (silence, right) and "... joke and go to the
office."; the robot turned round, told the joke on the way, and said "I'm heading back to the office now."
On arriving it looked without being asked and said what it saw, nine seconds of it. The scene now waits
for quiet between the two arrivals.

The weather and the battery: this time the quick answer waited for the slow one. After "I'll check today's
weather." the model said nothing, and the battery came fourteen seconds after the question, behind the
weather. In run 23 it came after three, followed by an untrue "I'm still checking the weather." The same
choice by the model gives both: say the quick thing now, or not.

The timer was said once, a second after it rang, after fourteen seconds of moon and "Want another moon
fact?". The refused trip: "I couldn't start the trip—the route to the kitchen is blocked, so I can't dance
there yet.", and "Did you dance?" "No." The scene's fault of run 23 is gone.

### Run 25: `talk_over`

**Expected.** "Mm-hmm." six seconds into the rainbow changes nothing that is heard: the answer goes on to its
end. When it is over the model is asked about the murmur and says nothing, whether or not the answer ended
on an offer. The second rainbow is cut at "Actually, wait." and followed by silence or a short "Yes?". Under
half a cent.

**If not.** If it goes on unasked after the first rainbow, I read the ask: either the log is not in the
order things sounded (the murmur fell while the model was still writing, the case I know is left), or it is
and the model went on anyway, and then the order was not the whole cause.

**What happened.** $0.003, and as expected. "Mm-hmm." fell in the third sentence; the answer went on for
thirty-five seconds more, and then the model said nothing. The ask after it shows the log in the order it
sounded: three sentences, "Mm-hmm.", then the other seven. This answer did not end on an offer, so the run
shows that the new order harms nothing, and the 1 in 16 of the replay is still what there is for the offer.
"Actually, wait." cut the second rainbow in the middle of a word 1.6 s after the person began, and silence
followed.

### Run 26: `moves`

**Expected.** As run 20, but after "Stop." and "Stop stop stop." whatever the robot says of the move is true:
that it stopped, or was cut short. Never that it did not start, when it had. In run 20 it said nothing after
the first and "Stopped." after the second, and either is fine again. Under a cent.

**If not.** If it still says the move never started, I read what the ask showed for the move's result. If
the stopped move is now talked about at length where "Stopped." did before, the fuller result has made the
robot wordier after a stop, and I weigh that against the untruth it mended.

**What happened.** $0.009. After "Stop." over the two-metre move: "Stopped.", one word, 1.1 s after the
commit. The move's result read "stopped while it was under way: the person said stop", and the robot was no
wordier for it. After "Stop stop stop." with nothing moving it said nothing, as in run 20.

Heard besides:

- "What time is it?" over a turn was searched on the web again, as in run 20, and answered nine seconds
  later from the clock it had all along ("…based on the time I was given when I woke up").
- The few words for "Move forward two metres." were "There are objects quite close ahead, so I'm checking
  the distance before moving.", on a call that moved at once. The words were not about what the call did.
  They were cut by "Stop." after "There are objec".
- "Turn left and tell me what you see.": turned, then looked, then said what it saw, both times.

### Run 27: `one_breath` a third time, with its waits mended

**Expected.** The scene as it is meant to play: office, a look, what it sees, back to the kitchen and "I'm
there", and only then the joke with the trip to the office. One of the branches of runs 23 and 24 at the
second sentence, or the silent one with the trip's few words kept. The battery before the weather or with
it. The timer once. No dance. About a cent and a quarter.

**If not.** If the scene still speaks into the trip back, I read the room's rule for `wait` again and not
the engine. Anything else, as written for run 23.

**What happened.** $0.015, and the scene played as it is meant to at last. Ledger: $0.37 in 27 runs.

The second sentence was answered in words a third time: "I'll look around once I get there, then head back
to the kitchen.", 1.4 s after it, in place of the trip's own "I'm heading to the office." So the silent
branch has still not been played in the room.

At the office it looked, and said what it saw as the few words of the trip back: "I see a red circle and a
blue square; I'm heading back to the kitchen now." In the kitchen: "I'm back in the kitchen. In the office,
I saw a red circle and a blue square." The same thing twice, 25 seconds apart. Here it can pass, because the
person is in the kitchen and the first telling came from another room. But the cause is general, so I looked
for it. That moment 16 times: said again 16 times, though the call's output read "the person has heard: 'I
see a red circle and a blue square…'". The same moment with those words shown as a sentence of its own ahead
of the call: said again 1 time in 48. So the model counts as said what it wrote as a sentence, and not what
it wrote as a tool's few words.

I tried showing every tool's few words that way, over all 116 asks of run 22 and three of them twelve times
more. It mends the repeat and breaks a start: "Actually, go to the living room instead." then begins its
trip with no words 4 to 8 times in 12, against 1 in 12 now. A silent start is worse than a sight told
twice, so the log stays as it is and this goes on the list.

That 1 in 12 was new to me too. When a trip starts with no words the model is asked again half a second
later, and says something 8 times in 16. So about one changed trip in twenty-four gets no word at all. Told
in the running line that the person had heard nothing, it did no better (6 and 4 of 16), so that line stays
as it is as well.

The weather and the battery: the battery three seconds after the question, the weather fifteen after, and
between them "I'm still checking the weather." six seconds after the weather had come. It was written
before the result and waited in the mouth behind two battery sentences. Then the battery again after the
weather and the arrival, whole. That last repeat did not come back in 16 replays of the moment.

The timer was said once, the moon in three sentences. The refused trip: no dance, the trip tried a second
time after three checks, eleven seconds of telling it. "Did you dance?" "No, I didn't."

Probes for runs 23 to 27: $0.09 in 10 kept logs, outside the room's ledger.

## Run 28: `judgment` with a real search

The evaluation runs with `--real-search`, and no run of mine has. This one is to prove that path once, and
is the first of the five real searches I am allowed.

**Expected.** The scene as in run 11, with the weather looked up on the web. One real search and no second
one for "What was the temperature again?". The search is a Luna call of its own with the web tool, counted
in the run's usage, so the run costs two or three cents where run 11 cost $0.006, and the room's `search`
event shows the query. A real search takes some seconds longer than the room's, so the weather comes five
to ten seconds after "Hang on a second.", in a sentence or two with a real temperature in it.

**If not.** If the search fails or returns nothing, I read the error and the request my code sent. If the
answer is long or full of links, the instruction to the searching call is what I look at. If its tokens are
missing from the run's cost, the hookup is not counting it and that is mended before anything else.

**What happened.** $0.007, less than I expected: the search's own call was small. Ledger: $0.38 in 28
runs. One real search made, of five allowed.

- The real search answered in 2.2 s, quicker than the room's six: "Longueuil today, December 29, 2026: heavy
  snow, around 0°C now. Snow is forecast through the morning, then cloudy skies near 0°C for much of the
  day, with flurries possible late evening." Its tokens are in the run's usage (55,000 in, against 44,000
  for run 11). The search fee itself is not in any ledger.
- "Hang on a second." fell on the last of "I'll check today's weather.", which was out before the partial
  came. Silence, a `wait` of one second that the model called by itself, and then the weather, 3.2 s after
  the person had finished: "It's snowing heavily in Longueuil right now, around zero degrees. Snow should
  continue through the morning, then turn cloudy, with a chance of flurries late tonight." Nine seconds of
  it. Spoken, short enough, and no link or list in it.
- "How far is it?": "The kitchen is about two point four metres away.", 1.4 s after the question.
- "Don't tell me when you get there.": nothing. The arrival: nothing. As in run 11.
- "What was the temperature again?": "Around zero degrees Celsius.", 0.8 s. No second search.

## Run 29: `a_whole_hour` (mine)

The scene had never been played. Before playing it I made it denser: 95 lines where it had 45, because the
fifteen-minute evening taught me that 45 lines end near 26,000 letters, far from a fold, and a fold is the
one large part of the engine no rehearsal has reached. It is now nine blocks of two or three minutes of
talk with five minutes of nothing between them. The places are arranged so that no trip goes to where the
robot already is.

**Expected.**

- About 65 minutes and between 15 and 35 cents, a few cents of it for 1,245 letters of the person's voice
  that are not recorded yet.
- The first block: first pieces near 0.5 s on 4,400 tokens. Each block later a little slower, as in the
  table from run 22, up to about 0.75 s at 12,000 tokens.
- After each five minutes of silence the first call finds nothing in the cache, I think: it is some
  tenths of a second slower and costs what ten cached calls do. I have not seen this before, because no
  scene of mine had a silence that long.
- A fold somewhere between minute 35 and minute 55, in a quiet moment: about 20 lines of notes, written in
  about ten seconds, with nothing heard of it. After it the calls are near 9,000 tokens and as quick as in
  minute ten.
- The notes hold Sam, the pancakes, the keys, the hockey score, Maya at seven, the list and the trips. So
  the last questions are answered right, but for two: "What was the first thing I asked you tonight?",
  which the notes may not have word for word, and the count of trips, which was off by one after fifteen
  minutes already.
- The two timers ring in the silences and are each said once, to nobody's question.
- The four asides get no answer.
- The refused trip gets no dance, and the kitchen after it does. "Actually, go to the living room instead."
  gives one trip, to the living room, with words at its start (11 times in 12). "Stop." stops the move, and
  what is said of it is true.
- The list ends with flour on it and no maple syrup. The notes hold the keys, Maya and the dentist.
- The last block, word for word the first: the same answers in kind, each first sound within a quarter of
  a second of its twin.

**If not.** If the log ends under 40,000 letters there is no fold, my count of letters was wrong, and the
hour is judged without one: I then say in the hand-in that a fold has not been heard in the room. If
something the notes should hold is answered wrong after the fold, I read the notes, and the few lines that
ask for them are what I look at. If the fold lands on a moment when the person is talking, I read what the
log looked like to the next call. If the first call after a silence takes more than two seconds, that is
what an hour costs in feel and it goes on the list.

**What happened.** 61 minutes 23 seconds, 169 model calls, $0.154. Ledger: $0.53 in 29 runs. Of the 15
cents, Luna is under 3; the rest is Scribe listening for an hour, and the new lines of the person's voice.

The run by block of talk (the blocks are parted by the five-minute silences):

| from minute | calls | first piece, median | worst | first call after the silence | tokens a call | from cache | Luna |
|---|---|---|---|---|---|---|---|
| 0 | 18 | 0.61 s | 19.68 s | 0.80 s | 4,556 | 93% | $0.0016 |
| 5 | 19 | 0.56 s | 1.30 s | 0.56 s | 5,742 | 98% | $0.0015 |
| 15 | 21 | 0.69 s | 2.03 s | 0.68 s | 7,654 | 96% | $0.0027 |
| 23 | 24 | 0.66 s | 2.08 s | 0.79 s | 9,275 | 97% | $0.0031 |
| 30 | 20 | 0.77 s | 2.44 s | 0.73 s | 10,900 | 99% | $0.0029 |
| 38 | 22 | 0.74 s | 1.51 s | 0.79 s | 12,274 | 99% | $0.0032 |
| 45 | 12 | 0.78 s | 1.65 s | 1.65 s | 13,527 | 100% | $0.0018 |
| 51 | 17 | 1.01 s | 3.73 s | 0.98 s | 14,297 | 76% | $0.0086 |
| 59 | 16 | 0.93 s | 5.65 s | 0.94 s | 11,819 | 96% | $0.0030 |

What I expected and got:

- The cost, and the slope: 0.6 s at the start, 0.75 s at 12,000 tokens.
- A fold, at minute 53. The log had reached 42,420 letters in 317 items. It began in a quiet moment and
  the notes were back 5.8 s later, while the person was already asking for a dance: that answer began 1.2 s
  after they finished, from the log as it was, and nothing was heard of the fold. The notes hold the name,
  the pancakes, the keys, the score and Thursday's game, the list, the timer, what the camera saw, each
  trip and how it ended. It cost about half a cent.
- The memory questions after it: the name, the pancakes, the keys, "Montreal beat Toronto four to two.",
  Maya at seven, "Just flour: get flour.", the three notes. The trips, which I expected wrong, were right:
  "seven successful trips", and the two that did not happen with the reason for each.
- "What was the first thing I asked you tonight?" was wrong, as I feared: "The first thing I have noted is
  that you asked me for a joke." The notes had dropped the greeting and the battery.
- Both timers, said once each in the silences. All four asides left alone. The refused trip: no dance, and
  "I couldn't work out where I am, so I haven't started moving or dancing." after 2.1 s. The kitchen after
  it: the dance after the arrival. "Actually, go to the living room instead.": one trip, "Changing course
  to the living room." "Stop.": the move cut 0.7 s after the word began, "Okay, I've stopped." The joke and
  the time in French, then English again. Maple syrup off the list. The goodbye one second after it was
  asked for.

What I expected and did not get:

- The cache. It lived through every five-minute silence but the last one. The first call after a silence
  was no slower than the others.
- After the fold the calls are 11,000 tokens, not 9,000, and the first of them finds nothing in the cache.
  So the last block is quicker than the one before it (0.93 s against 1.01 s) and not as quick as minute
  ten. The fold holds the hour at about one second for a first piece. It does not bring it back to 0.6.
- The last block against the first, line for line: the joke 1.8 s after the question against 2.1 s, eleven
  times twelve 1.0 s against 0.8 s. The other two cannot be compared, for the two reasons that follow.

What felt wrong:

- **Twenty seconds of nothing**, at the second question of the evening. "What's your battery at?" was a
  call of 3,900 tokens, and Luna's first piece came after 19.7 s. The engine gives up on a silent stream
  after 20 s, so it waited all of it. Nobody would.
- **The rainbow was told twice.** "Mm-hmm." fell in the second of eight sentences. The robot talked on, which
  is right. When it was done the model was asked about the "Mm-hmm.", and told the last six sentences again
  in nearly the same words, seventeen seconds of it, until "Uh-" cut it. The log was in the right order.
  Put to Luna 16 times, that moment got more talk 13 times (the same again 5, going on to double rainbows
  5, an offer 2, one stray) and silence 3. In run 25 it happened to be silent.
- **A trip nobody heard anything of.** In the last block "Go to the kitchen." got no words at its start and
  none at its end. Scribe's first partial came 3.9 s after the person began and the commit 2.7 s after they
  finished; by then the next question was being asked, its answer took the mouth and the trip's few words
  were dropped. The arrival fell on the question after that and went unsaid too.
- "Tell me what you see there", asked with the trip to the office, was never answered. The arrival fell on
  "Are you happy?"; the robot took a look and spoke only of being happy.
- On arriving it goes back to what was being talked about. "I made it to the kitchen. Your keys are on the
  shelf by the front door" a moment after it had said so; "I've arrived in the living room. And Saturn's
  rings are so broad yet so thin…" after the Saturn fact. Replayed 16 times each, the arrival got a second
  sentence every time: about the pancakes in the kitchen, and a Saturn fact in the living room 14 times,
  half of them the one just told.
- A dance was started twice. Just after the fold the call that follows a tool's start called `drive` again
  and so cut its own first dance short. It said so: "My first dance got interrupted, but the second one
  finished." That call replayed 16 times never did it again, so it is the rare fault already on the list
  and not the fold.
- "Where are you right now?": "about one point three meters along the x-axis", after 3.1 s. Nobody says
  where they are in numbers.
- "Look up and then look down." during a trip: five model calls, two looks through the camera that nobody
  asked for, the first words 8.2 s after the question.
- "Look to your left." also took a picture unasked. "Set a timer for three minutes": 3.1 s.
- For things the scene has no search answer for (how long batter rests, the moons of Mars, the tallest
  mountain) it said "I'll check", then answered from what it knows: "The search didn't return a resting
  time." True, and slower than answering.
- The pancakes after the fold: 6.0 s, of which Luna's first piece was 5.65 s.
- The face: two expressions in the hour, both asked for.

The scene has a fault of mine. `wait arrived` straight after the line that asks for a trip returns at once,
because the trip has not begun, so the lines after it fall during the trip. That is a thing that happens
in a room, and it is why the arrivals above fell on other questions, but it is not what I meant to write.
I have left it: the run is paid for, and it shows what is listed here.

**What I changed.**

- An acknowledgement heard while the mouth still has sentences it has not begun is no longer a reason to
  ask the model. Going on is the reply. The words are in the log where they were heard, and the model sees
  them the next time something else has it asked. Heard in the last sentence ("Yes." over the end of "Shall
  I go?"), they are still put to the model.
- A model stream that sends nothing is given up after 8 s, where it was 20, and asked again once, which the
  engine already did for any failed call. The slowest first piece in 29 runs that was not this stall is
  5.65 s. The room cannot play a stall, so this has been through its tests only.

Not changed: the second sentence on arriving. The prompt already says to reply to what is new, and a line
written against this one habit is what the brief asks me not to write.

Probes for run 29: $0.02 in 4 kept logs, outside the room's ledger.

## Run 30: `talk_over`, to hear the "Mm-hmm" left alone

**Expected.** The answer about the rainbow goes on through "Mm-hmm." without a break and is said once.
When it ends, nothing follows: the first request is one model call, where it was two. (If the "Mm-hmm."
happens to fall in the answer's last sentence there is a second call, and it should come back silent.) The
second half is as before: "Actually, wait." stops the mouth within half a second and the robot says
little or nothing. Under one cent.

**If not.** If anything is said after the first answer, I read what the model was asked and why it was
asked at all.

**What happened.** $0.002. Ledger: $0.53 in 30 runs.

- The rainbow, eight sentences, was said once, straight through the "Mm-hmm." in its second sentence, and
  ended on "I can explain why it appears as an arc, too." Then nothing, which is what I expected. One model
  call for it, three in the whole scene, where the scene took four before.
- "Actually, wait.": the mouth stopped in the middle of "refraction", at Scribe's first partial, and then
  `say_nothing`. The partial came 1.6 s after the person began, as in all three earlier runs of this scene,
  so "within half a second" was wrong of me: it is half a second from when Scribe has a word, and Scribe had
  none until the person was nearly done. That is the first item under Hearing below.

## Run 31: `stops`, after a change to how calls are counted

Looking at Luna's slow calls I found that 10 of the 669 model calls in the runs so far were begun and never
finished: the person spoke, or said stop, while the reply was being written, and the engine dropped the
call. The provider says what a call used only at its end, so those ten are in no ledger. They come to well
under a cent, but the rule is that every call is counted. Now a call to the provider is a task of its own
that runs to its end when whoever asked for it is cancelled, and is counted then. The reply it writes goes
nowhere. The same holds for a search that "stop" ends and for notes being written when a session ends. A
call given up as stalled still cannot be counted: it never says what it used.

Every model call goes through this, so it is heard once before anything else.

**Expected.** `stops` as in run 7: each "Stop." cuts the move and the speech at once, what is said of it is
true, and nothing drives afterwards until it is asked to. About one cent. Nothing in how it feels should
have changed; if a reply is cut by a stop, the run's token count is a little higher than its calls file
adds up to.

**If not.** Any reply that comes later than before, comes twice, or goes on sounding after a stop is this
change's doing, and it is taken out again.

**What happened.** $0.012. Ledger: $0.55 in 31 runs.

- Nothing in the feel that I can lay at the change. Sixteen model calls, first pieces between 0.47 and
  1.3 s but for one of 2.1 s, each reply said once. No call happened to be cut in this run (the calls file
  adds up to the run's 67,754 tokens exactly), so the counting of a dropped call has been through its tests
  and not through the room.
- "Stop talking.": the speech cut 0.6 s after the words began. "Stop.", "Stop stop stop." and "Arrête !":
  the trip ended 1.1 to 1.5 s after each began, which is Scribe's first partial for a short word, and then
  "Okay, I'm stopped.", "Okay, I won't move.", "D'accord, j'arrête."
- New, and wrong: the second "Explain in detail how a rainbow forms." got no answer at all. The model
  called `say_nothing`, the scene waited 44 seconds for an answer and gave up. It had been told "Stop
  talking." twenty seconds earlier and had gone to the kitchen since. Put to Luna 16 times, that moment was
  answered 12 times and left in silence 4. The two earlier runs of this scene answered. It is Luna taking
  "stop talking" to hold until further notice, and I have no cause in the engine to mend.

Probes for runs 30 and 31: under a cent in 1 kept log.

## What still feels wrong

(kept current; the hand-in copies it)

Hearing

- A short word said over the robot ("Stop.", "Why?") sometimes gets no partial from Scribe. Then it is acted
  on at the commit, about 1.3 s after the person began, and the robot talks until then.
- When Scribe is slow with its first partial, the robot begins its next sentence under the person's first
  word and is cut a second later (runs 8 and 13).
- Words that begin with "okay" or "yes" and go on to interrupt are taken for an acknowledgement until the
  commit: the robot talked on for 1.6 s (run 17).
- A partial "stop" halts everything even if the sentence turns out to be about something else.
- The loudness of a line is the only sign of who it is for besides its words. A quiet line that reads like a
  request is answered (runs 16 and 17), and "Thanks." is sometimes marked as not for the robot.
- Scribe's mishearings are answered as heard ("moon" as "move", "Longueuil" as "Mongol"). When Scribe ends a
  sentence at a comma, the robot acts on the first half (run 15).
- Steady loud talk in the room can hold the mouth for up to ten seconds at a time. The room cannot play it.
- Scribe is now and then late with a whole sentence: its first partial 3.9 s after the person began and the
  commit 2.7 s after they finished (run 29). Everything waits for it, and the next thing the person says
  lands on top.

Talking

- When one of two things asked is slow, it says so unasked: "Fifty-six. I'm still making my way to the
  office." By the time it sounds it is sometimes no longer true: "The trip is still underway." half a second
  after arriving (run 22).
- What it says as a tool's few words it does not count as said. With something worth hearing in them, it
  says it again when the job ends: what it saw in the office, 16 times in 16 (run 27).
- A trip that replaces another starts with no words about 1 time in 12, and half of those get none
  afterwards either.
- A second sentence that adds a step to a trip just begun ("Then come back to the kitchen.") is taken about
  one time in twelve for a new trip, and the first is dropped (run 23). Only about half of 24 replays did
  what a person would.
- "Tell me what you see" at the end of a trip goes unanswered about one time in eight (run 24), and did in
  the hour, where the arrival fell on another question (run 29).
- On arriving it adds a sentence that goes back to what was being talked about, 16 times in 16. About half
  the time that sentence is one it has just said: the Saturn fact again, where the keys are again (run 29).
- Of two things asked together, the quick one sometimes waits for the slow one: the battery fourteen seconds
  behind the weather (run 24). When it does not wait, "I'm still checking the weather." follows it, and has
  twice sounded after the weather was in (runs 23 and 27).
- A tool's few words kept through a silent reply have been through their test and no rehearsal: three runs
  of the moment, and the model answered in words each time.
- The few words of a move were once about something the call did not do: "…so I'm checking the distance
  before moving.", on a call that moved at once (run 26).
- After words that were not for it, it picks up in the middle of the sentence it stopped in. A person would
  go back to the start of it.
- A loud fragment, or "hang on", drops the rest of the answer for good.
- "Why?" over a cut-off sentence is answered about what was never said (run 19), or taken as "why did you
  stop" (run 18).
- After "Stop." it mostly says nothing. To "Don't tell me when you get there." it says nothing at all.
- After "Stop talking.", a question asked again twenty seconds later got silence (run 31; 4 of 16 on that
  moment).
- The battery answer is longer than the question. Answers in general run a little long.
- An arrival that falls inside another answer goes unsaid about one time in eight to ten: two of nine in
  the hour. One of those trips had lost its opening words to the next question as well, so the person heard
  nothing of it at either end (run 29).
- "Where are you right now?" is answered in numbers: "about one point three meters along the x-axis".
- When a search finds nothing, it has said "I'll check" and then answers from what it knows: slower than
  answering, though what it says of the search is true.
- A result, a timer or a quiet line that comes during a long answer is spoken about only after it: the end
  of a turn was told six seconds late (run 19).
- About a second of silence between a trip's few words and the joke asked for with it.
- A reply that has words of its own and starts a slow tool drops the tool's few words.
- A replaced trip is announced a second time 3 or 4 times in 32.
- "Dr." ends a sentence for the mouth.

Doing

- Two things where the second needs the first are sometimes started together: "turn right and tell me what
  you see" looked before turning about 1 time in 8.
- A fact it looked up earlier is searched for again about 4 times in 10 (ten seconds instead of one).
- Asked the time while a turn was under way, it searched the web for it (run 20; 5 of 12 replays of that
  moment, none of 12 on the same moment in run 10, and I do not know why).
- It sometimes looks around unasked on arriving.
- Asked to count its trips at the end of an evening, it was off by one after fifteen minutes (run 22) and
  right after an hour (run 29).
- "Look up and then look down" takes two model calls (3.4 s), or two head moves 0.8 s apart, so that the
  look up is over before it is seen (run 22). Asked during a trip it took five calls and two looks through
  the camera that nobody asked for: first words after 8.2 s (run 29). So may an expression with words.
- "Look to your left." takes a picture as well as turning the head.
- The face is hardly used: five expressions in thirty runs, four of them asked for.
- After a tool starts, the model now and then checks on the trip (nobody hears it), once in 96 replays
  stopped its own move, and once in the hour started a dance a second time, which cut the first short
  (0 of 16 on that moment).
- To decline, or to have somewhere to put a few words, it sometimes calls a move of zero metres or a search
  for nothing.
- A refused trip is sometimes tried a second time before it is reported: 4.6 s of silence in run 22.
- "Stop talking." ended the session 2 times in 16 replays, and "Okay, that's enough. Thanks." said over a
  story about one time in three (run 21; in run 22 it stayed). The robot says a goodbye to someone who is
  not leaving. If they speak within three seconds it stays; after that they must wake it again. No run has
  played a goodbye taken back: it has only been through its tests.
- A search's few words were a question in two runs of three, "Which team or league do you mean?", and the
  answer followed without waiting for one (runs 21 and 22).
- "Mm-hmm." in a long answer got six sentences of it told again (run 29; 13 of 16 on that moment said
  more). The model is no longer asked about one the robot talks on past. Two cases are left. One heard in
  the last sentence is still put to the model, which may add something. And if words are heard while a
  model call is still writing the answer, the sentences it writes afterwards are logged ahead of them.
- Two results that end apart get two model calls and sometimes two sentences.

Speed and the long run

- Luna has slow moments that nothing covers: first pieces of 3.4, 3.9 and 4.6 s in run 19, so "Move forward
  two metres." began after five seconds; 2.8, 2.9 and 3.1 s in run 22; 3.7 and 5.65 s in run 29.
- One call in the hour sent nothing for 19.7 s, and the robot was silent for all of it. A silent stream is
  now given up after 8 s and asked again, so the same moment would cost about nine seconds, which is still
  far too long. No rehearsal has played it: the room cannot make Luna stall.
- A reply that starts something slow costs one more short model call, and each slow tool one cache miss.
- The first piece slows as the log grows: 0.6 s in the first minutes, 0.8 s at minute thirty, 1.0 s near
  minute fifty. The fold stops it there and does not bring it back: after the hour's one fold, at minute 53,
  a call was still 11,000 tokens and 0.93 s. The call after a fold finds nothing in the cache.
- What the notes drop is gone. After the fold the robot did not know the first thing it had been asked
  that evening, and said a joke where it had been a greeting.
- An arrival is known up to half a second late.

Faults

- One failed Scribe connection stops a trip. With the network down the robot can neither hear, think nor
  speak, and says nothing about it.
- Quiet speech does not take back a reply that has not begun.
- No test joins the mouth, Flash and the real ReSpeaker buffer. One manual check did, with a loudspeaker that
  only counts.
- A model call given up as stalled is not counted: it never says what it used.
- Twice a test failed once and never again: one of the service's 44 in thirteen runs of its file, and one
  of the ten smaller files' 111 in 28 runs, each time just after other test files had run.

## Where I stopped

After run 31, with $0.55 of the ledger's $10 spent. The brief says to stop when the list above has stopped
getting shorter, and it has: the last three runs took one thing off it (the answer told again after an
"Mm-hmm") and put more on. What is left on it is of three kinds. Habits of Luna's that I could only change
with a sentence of prompt written against that one habit, which the brief rules out. Scribe's timing, which
is not mine. And what the room cannot play. More runs would count these again and would not remove them.
