# Voice3: the architecture, reviewed

Two reviewers read `4 - architecture.md` as first committed (`43cdeb8`), with the brief and documents 1 to 3.
Neither saw my reasoning. Both were asked the brief's question: the three things most likely to make this fail
in a real room, and nothing about style or hardening.

- **Opus**, as a fresh subagent.
- **Astra**, through `codex exec`, read-only, with the brief's prefix.

They agreed on the worst fault without knowing of each other. Where a point could be measured, I measured it
before deciding: 13 small sets of direct calls to Luna, **$0.021**, outside the room's ledger (the hand-in adds
this to the earlier probes). The scripts are not in the repository; the figures are below and in document 4.

## What they found, and what I did

| # | Who | Finding | Decision |
|---|---|---|---|
| 1 | both | At an interruption the model is shown words as said that the person never heard. "Why?" two words into an answer is judged against the whole answer, and a result queued behind a joke can vanish. | **Taken.** The log now shows only what has sounded. What the mouth still holds is one line made for that call. |
| 2 | Opus | A pause of three seconds at most resumes over a person who is still talking. | **Taken.** The wait lasts while they talk and until they are answered; three seconds after the ears go quiet; ten at most. |
| 3 | Opus | "Newer words take the wheels" makes a chat during a move cut the move short, when the model sends the next step in the chat's reply. | **Taken**, as he proposed: the wheel tools take `when`, `now` or `after`. |
| 4 | Astra | A step that follows a result was stamped with the time of the latest words, so old work could move after a stop. | **Taken.** A reply to a result carries the time of the words that began that work. |
| 5 | Astra | A slow tool called without words leaves eight seconds of silence, and the design leaned on a prompt the brief says fails. | **Taken, differently.** His fix (ask again with tools off) was measured and fails. The slow tools take the words as an argument. |
| 6 | Opus | `say_nothing` has a result, a result is news, so it loops. | **Taken.** Its result is never news. Nor is `end_session`'s. |
| 7 | Opus | A reply with neither words nor `say_nothing` was undefined for a waiting mouth. | **Taken.** Words replace; no words resume. |
| 8 | Opus | "Yeah" said over the robot's last syllable is dropped as an acknowledgement, and the robot stands there. | **Taken.** It is dropped only if the mouth still has speech to play when it arrives. |
| 9 | Opus | A call in flight can hold up the person for seconds, not the half second I wrote. | **Taken.** A call that has produced nothing is cancelled when the person speaks. |
| 10 | Opus | A trip accepted and then held is invisible: "On my way", and it stands still. | **Not taken.** Written down as a risk. The waits are short, the room cannot show them, and `check_navigation` gives the reason when asked. A line pushed into the log by a running tool would be a second way for tools to speak. |
| 11 | Astra | The loudspeaker has no pause, and "to the sample" claims more than the clock can know. | **Taken.** The document now says how pausing is built and how exact it is. |

## What the measurements changed

**The line for unsaid words must come before the person's words.** Same scene (an answer about rainbows, two
words in), same line, 4 calls for each thing the person might say:

| The person says | Line after their words | Line before their words |
|---|---|---|
| "Why?" | answered 4 | answered 3, a face first 1 |
| "What time is it?" | ignored 3 | answered 4 |
| "Wait, sunlight or any light?" | ignored 4 | answered 4 |
| "Wow." | left alone 4 | left alone 3 (once a lone emoji) |
| "Mm, okay, that's cool." | not run | left alone 4 |
| An aside, quiet | answered 1 | left alone 4 |
| An aside, loud | not run | left alone 4 |

With the line last, the model treats it as the thing to respond to and carries on with its answer. With the
person's words last, it responds to the person.

**Luna writes one thing per reply.** Asked for the weather, a trip, a move, or a turn and a look, its first reply
was a lone tool call in 54 of 64 tries, and for the search in all 16. I had measured "words before the call, 5 of
7" in the research and built on it; that was too few tries and a kinder prompt. Two fixes were tried:

- Ask again at once with tools switched off, so it has to speak: "I can't check the forecast right now", 17 of
  24. With its tools hidden it believes it cannot act.
- Ask again with tools on and a line saying the person has heard nothing: words 10 of 12, but with a needless
  call each time, and silence twice.
- A required `say` argument on the tools that take time: words in 14 of 14 calls, at no extra call.

**The same grain shapes ordinary talk.** "How are you doing?" can come back as a smile alone. The ordinary agent
loop covers it: the smile's result is news, the model is asked again, and then it speaks. Document 4 now says
that this is the loop, and counts the cost (0.4 s a step).

**A sentence in the prompt cost more than it gave.** "Until then there is nothing new to say about it" was in
the first design to stop a status line being repeated. The loop no longer asks when nothing is new, so the
sentence is gone. And "answer what is said to you" alone left "How are you doing?" unanswered during a move, 11
of 11; with "also while you are busy with something else", 4 of 5 answered.

**A little thinking is not a free improvement.** `reasoning.effort="low"` answered the time question more
reliably in one wording, and answered asides it should have left alone (7 of 8). It stays `none`.

**`when` on the wheel tools.** With it: a change of mind mid-trip was `navigate_to(now)` 5 of 5; a dance asked
for mid-trip started nothing early, 5 of 5; "turn right instead" mid-move was `turn(now)` 3 of 5. Without it,
and told only that a new move ends the old one, the owed turn was sent in a chat's reply 2 of 5 while the words
said "I'll turn left once I finish moving": the model meant "after" and had no way to say it.

## What this says about the design

The four sentences at the top of document 4 stand. What changed is how much is asked of the model in one reply
(one thing, not two) and how honest the log is at the moment it matters most (an interruption). Both reviewers
found no conflict with the Responses API, the sockets or the loudspeaker.

The probes also say something I have to carry into the build: Luna's judgement with thinking off moves a lot
with small changes of wording, and the samples here are small. The prompt will be settled against the rehearsal
room, not against these tables.
