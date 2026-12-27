# Expressions: what decides Bloop's face

> **Status: tentative-needs-more-thinking.** This is the shape we were leaning
> towards on 2026-12-21. Don't build `robot-eyes` from it yet. Only the replay
> in "First step" is meant to happen before more thinking.

Goal: the face follows what is happening to Bloop and what is being said, while
it is being said.

The eyes exist: twenty expressions in `firmware/eyes`, chosen by sending a
name over USB serial. Nothing on the robot sends one yet.

## What Arlen asked for

- Expression comes mostly from robot state (blocked, battery low, moving fast)
  and from conversation.
- Something like a decision model (Jev) reads the conversation and picks.
- People react *as* they hear and *as* they speak, not when a turn ends.
- Watching faces is optional. It will often be off, because it costs battery.

## The shape

One small service, `robot-eyes`, reads the telemetry hub and sends expression
names to the ESP32. The first layer with something to say wins.

| Layer | Examples | Decided by |
|---|---|---|
| 1. Reflexes, 2–3 seconds | picked up → surprised, blocked while trying to move → annoyed | plain rules |
| 2. Conversation | reacting to the person, a face for each sentence Bloop says, thinking | Jev, and the voice status |
| 3. Resting face | battery low → sleepy, driving fast → excited, otherwise neutral | plain rules |

Low battery is a resting face so that it doesn't cover up a whole conversation.
Jev is told about it too, so Bloop can still look tired while talking.

## While the person talks

- Scribe sends the sentence so far about once a second. Ask Jev on each one.
- `listening` is one of the choices, and the usual one. Change the face only
  when Jev is fairly confident: early transcripts get revised, and the face
  would twitch.
- A reaction stays while Bloop works out its answer. `thinking` shows only if
  there was no reaction.

## While Bloop talks

- Voice2 already queues its reply a sentence at a time. Ask Jev about a sentence
  while it waits, and change the face as that sentence starts, or just before.
- If Jev hasn't answered in time, keep the current face.
- Voice2 has to change a little for this. It publishes a sentence only after it
  has been spoken, and would need to publish the current and next ones.

## If Jev is slow or offline

Reflexes, listening, thinking and the resting face all still work.

## Why not a tool call

In voice2 nearly every tool call leads to another call to the main model, so
each expression would add delay and cost, and the model would have to remember
to do it. A tool may still suit requests like "make an angry face".

## Where the eyes look

Separate from the expression, and optional. The voice telemetry already says
which direction a voice came from, so Bloop could glance that way with the
camera off. Face tracking could come later. Both would only send `look x y`.

## First step: a replay

Before any service, replay conversations as they unfolded, partial sentences
included, and choose a face at each step with Jev and with a small ordinary
LLM. Watch the results in the Mac viewer.

- Do the choices feel right?
- Is the timing right, or does the face trail behind?
- Does it twitch?
- Is Jev better than the small LLM, or just cheaper?

`tests/fixtures/voice2/scribe` has real Scribe messages with their timing, but
they are mostly short commands. This needs some real conversation, recorded with
the consent of whoever is in it.

## Still to think about

- **The delay.** A partial comes about once a second, voice2 publishes every
  0.2 s, the hub sends five times a second, and TypeSafe claims 70–500 ms for
  Jev. Short phrases often arrive only when finished, 0.7–1 s after the last
  word. Is that quick enough, or should Bloop also react to sound alone, such as
  a sudden loud voice?
- **The hub or straight from voice2?** The hub is simpler. A direct line would
  be quicker, which matters most when a sentence starts.
- **What counts as blocked?** `safety_blocked` only says something is in the
  way, so it is probably also true when parked facing a wall. The rule needs to
  know that Bloop is trying to go forward.
- **When does a reaction end?** After a time, at the next sentence, or when the
  conversation moves on?
- **How confident is confident enough?** The replay should tell us.
- **Body and face together.** `express` already does wiggle, spin and shake.
  Should they come with a face?
- **Mood.** The [June plan](2026-06-13%20-%20robot-state-architecture.md) has a
  longer-term mood, which isn't built. It is left out here. Later it could be
  one more thing Jev is told.
- **Privacy.** Jev would be one more company receiving what is said around
  Bloop.
- **Getting Jev.** Its own API reportedly has a waitlist, while Vercel and
  Cloudflare reportedly don't. The price was reported as about $0.04 per million
  input tokens. None of this has been tried, and it all comes from articles, so
  check TypeSafe's own documentation first.
