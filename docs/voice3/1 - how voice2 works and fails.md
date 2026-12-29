# 1. How Voice2 works, and how it fails

Written for myself before designing anything. Sources: the code under `src/voice2/`, `src/robot_voice2.py`,
`config/voice2_system_prompt.md`, `docs/plans/voice2-results.md`, the two 28 December recordings, and the two
baseline rehearsals (`walk_and_talk`, `long_evening`).

## One request, from the microphone to the loudspeaker and the wheels

"Go to the kitchen." said in a session:

1. **Mic → Scribe** (`scribe.py`). Mic frames pass an RMS gate (`UPLOAD_RMS_MIN`, scaled by the board gain) with a
   pre-roll and a tail of silence, and go up Scribe's websocket. Scribe sends a partial about once a second and a
   commit 0.6 s after the voice stops (`vad_silence_threshold_secs`). Each becomes an event:
   `("partial" | "commit", text, heard_at, loud)`.
2. **Event loop** (`conversation.py`). One loop takes events in order. A partial calls `speaker.person_started()`,
   which holds all speech back. A commit is first checked against fixed phrase lists (`words.py`: stop, quiet), then
   becomes a `Request` with its own task.
3. **The request's chain** (`chain.py`). `think` calls the Responses API, streaming, with `previous_response_id`, so
   each request is its own stored chain. The model's text is cut into sentences and handed to the speaker. Function
   calls are run **one after another** (`for call in calls: await run_tool(...)`), then the model is called again
   with their results. This goes round until a response has no calls.
4. **What the model is shown.** `input_for` rebuilds the last 40 entries of a shared `record` (strings such as
   `Person: …`, `You: …`, `[trip under way, for “…”]`) into turns. The system prompt (69 lines) plus notes, todos,
   timers and "Your request: …" go in `instructions`.
5. **Speech** (`speaker.py`, `flash.py`). One line at a time: a Flash websocket per sentence, audio fetched whole or
   streamed, written to the loudspeaker. When a line has played, `You: …` is added to the record. When it is cut,
   `[cut off]` is.
6. **Wheels** (`wheels.py`). `navigate_to` goes through `Wheels.take`, which cancels whatever the wheels were doing
   for another request, checks the request was heard after the last stop, and asks the nav socket. A watcher polls
   `nav_status` and posts `work_ended` when the trip ends, which calls the chain again with the news.

Measured at a good hour in the room: commit lands 0.7 s after the last word, the first sentence 0.6–0.9 s after the
commit, sound 0.35 s after that. About 1.7 s of silence for a plain answer. For a trip it is far worse (below).

## The five problems, and where each comes from

### 1. It answers anyone

`Conversation.on_commit` makes a `Request` of every commit that is not a stop phrase. Nothing asks whether the words
were for Bloop. The only gate is loudness while the robot itself is speaking (`loud`, `talks_over`). The model has a
`stay_quiet` tool, but it is asked to judge only after a whole request has been started for the words, and with
nothing but the text. The 28 December recording shows it: "Now, there's nine of them. Holy crap!" (someone talking
to someone else, mid-trip) got three replies.

### 2. It repeats itself

Three sources, all structural:

- **A tool call after spoken text sends the model round again**, and the next response restates the opening. In the
  recording: "Sure—I'll head to the kitchen, then do a little dance." then "I'll head to the kitchen, then do a
  little dance." The stored chain holds the first sentence as an assistant message, but the model does it anyway.
- **`start_job(say=…)` speaks a line, and the model's own text speaks one too.** Baseline: "I'll head to the
  kitchen." then "I'll check the time and head to the kitchen." Two channels for the same words.
- **Several chains answer the same thing.** Each request has its own chain, and each sees the others only as notes
  in the record. The arrival was announced by the trip's chain ("I'm in the kitchen now.") and again by the chain of
  "How far is it now?". In the recording, the arrival got "I made it … but another request took over the wheels"
  and then "I made it to the kitchen and did a little spinny dance." (it had not danced).

### 3. Requests and replies overlap, with poor coordination

One independent chain per utterance is the design, and the only coordination is text notes in the shared record
("Another request is answering this"). Two chains can speak about the same event, take the wheels from each other
(`Wheels.take` cancels the other request's move: "another request took over the wheels before I could dance"), and
neither knows what the other is about to say. An utterance split by a pause ("…tell me what you see." / "Then come
back to the kitchen.") becomes two chains that each plan the whole job.

### 4. Tool calls are slow and sequential

- `chain.think` awaits each call in turn, and a model round sits between each step.
- The prompt's job ritual adds rounds: `start_job` → `update_todos` → `where_am_i` → `update_todos` → `navigate_to`.
  In the baseline the wheels got "Go to the kitchen" **4.4 s after the commit** (7 s in an earlier run), after five
  model calls.
- A long tool blocks its chain: the 6 s search holds that chain's reply, and anything said in the meantime needs
  another whole chain (which is why problem 3 exists).
- The hosted `web_search` sits in the tool list of every call. The results doc measured 0.3 s added to every call
  and 3.5–7.3 s at bad hours.

### 5. Room noise holds replies back and loses words

- `speaker.person_started()` runs on **any partial**. From then until a commit or `lost_input` (3 s), every line is
  held (`play_next` returns while `person_speaking`). A partial made of noise, or of someone across the room, holds
  the robot's reply.
- The upload gate is plain RMS. Motor noise opens it, Scribe hears "words" in it, and those partials/commits become
  holds and requests.
- A partial also **cuts** the line in the air when it is "loud" for 0.35 s and has three words. Then the commit is
  a request of its own. What was cut is marked `[cut off]`, and the rest of the answer is dropped, so "okay" style
  talk-over throws words away (the recording: "There, I did a little wiggle and spin. [cut off]").
- Fragments are requests: "Uh-" and "And-" were each committed, and "Uh-" started a chain.

## Other things the evidence shows

- **It says it did things it did not.** "I did a little dance!" with no move sent. The model was told the trip
  arrived and narrated the plan instead of doing it. Nothing ties "say you did X" to "X ran".
- **Expression before words.** An expression tool call before any text cost about a second in the baseline (8 s
  once, per the brief), because every tool call is a model round.
- **Cost.** `long_evening` (17 min): 664k input tokens, 211k cached, $0.19. Every request re-sends prompt + 40
  entries + tool list (about 6k tokens) and every tool round adds a call. Stored chains per request mean the cache
  prefix is the instructions only when the instructions do not change, and they do change (notes, todos, timers and
  "Your request" are appended to `instructions`), so most calls miss the cache.
- **Memory.** 40 record entries is the whole memory besides notes. In a long session the start falls off the end.

## What is worth keeping

These are fixed by the brief or are simply right, and I take them as they are:

- `wheels.py`'s ordering rule: every move carries `heard_at`, and nothing heard before a stop moves after it. The
  receivers enforce it too. `tests/test_stop_ordering.py` asks the questions.
- The stop phrase reaching the wheels without waiting for the model.
- "Only what was said aloud counts": the record gets a line when it has played, not when it was written.
- `scribe.py`'s connection handling (reconnect, backlog, forced commit) and `flash.py`'s one-line synthesis.
- `gaze.py`, `bearing.py`, `recording.py`, the wake word, the service's shell around a session, the telemetry it
  publishes.

## What the failures have in common

Voice2 treats each utterance as a job with its own private conversation with the model, and treats speech as the
side effect of that job. A person does the opposite: there is **one** conversation, and jobs hang off it. Everything
in problems 2, 3 and 4 follows from the first choice. Problems 1 and 5 follow from having no step between "Scribe
heard sound" and "act on it" other than a phrase list and a loudness number.
