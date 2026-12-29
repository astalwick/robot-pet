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

## What still feels wrong

(kept current; the hand-in copies it)

- Luna sometimes starts a search with an empty query alongside other tools, to have somewhere to put a few
  words. The search answers at once that there is nothing to search for. It costs nothing but shows in the timeline.
