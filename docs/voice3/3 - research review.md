# 3. The research, reviewed

An Opus agent that had seen none of my thinking was given the brief, document 1 and document 2, and asked whether each verdict holds for Scribe, Luna and Flash, and what would most likely fail in a real room. It read the providers' documentation again, and it found two things in the repo I had not used: the measurements in `docs/plans/voice2-results.md`, and the robot's own microphone recordings in `data/voice-recordings/`.

Below is what it said, what I did about each point, and what it changes. Document 2 has been corrected to match. The new measurements cost $0.008 in direct Luna calls (about 210 of them).

## Verdicts it called wrong or thin

| It said | What I did | What changes |
|---|---|---|
| The loudness mark was tested with a mark I typed, not a level from the mic. In the real recordings an aside and several real requests sit at the same level. | Measured the recordings myself: the same. Near speech is 2,000 to 5,000; "End session." and the aside are both near 550; driving is 300 to 1,000. | The verdict is now "unproven". Loudness stays a hint the model is given, never a rule that acts by itself. Words that are an order (stop, a goodbye) work at any level. |
| The model as judge was tested on short histories, and Voice2's notes record it going silent on real requests (29 of 40 jokes after "Be quiet."). | Tried to reproduce the bias: after six overheard lines left alone, real requests were answered 24 of 24, and a joke after "Be quiet." 8 of 8. | Not settled: my histories are still short. The long scene has to show it, and the hand-in has to say what it showed. |
| "Start at the commit and drop the reply if the person goes on" is undercut by my own numbers: the next partial is up to a second away, and a started tool cannot be dropped. | Measured what Luna does with a half-sentence: left alone 15 of 15, and understood with its second half 9 of 9. | The verdict now says "with a hole". The design must not lean on dropping a reply in time. It leans on the model not answering a half-sentence, and on one conversation in which the second half simply follows the first. |
| A list of acknowledgements is not safe on a partial ("Okay." grows into "Okay. Can you…"), and "okay" may be the answer to the robot's own question. | Checked the second: after the robot's question, "Yeah.", "Okay." and "Mm-hmm." were taken as a yes 9 of 9. | The list applies only to a commit, and only while the robot is speaking. Anywhere else the model reads the word. |
| Search in a call of its own was already measured by Voice2's builders: first words sooner, the answer two seconds later. | Read it. | Verdict changed to "works here, at a known price", with their numbers. |
| "Showing the model its own words" rested on 3 trials. | Ran 25 across five kinds of request, then 56 more on the one that failed. | A real finding: after a search that has only started, Luna says "I'm checking the forecast" again 4 times in 5. The cure is two things. The model is not asked again while nothing has come back, and the prompt says how slow tools behave (9 of 10 silent). The same trials showed Luna often makes one call per round, so it has to be asked again after a call that finished. |

## What it thought most likely to fail in a real room

1. **A television, or steady talk.** Never tested. It defeats "commit when the partial stops changing", and the person's request can arrive glued inside television text. Scribe also commits by itself after about 36 s of unbroken speech.
   *What I take from it:* no rule in the design may wait for the room to go quiet. A reply, a late result and the end of a session are timed from what the robot and its person did, not from silence in the room. A request buried in a television's sentence is still one transcript, and the model has to find it. I cannot test this in the room without many new clips, and I will not claim it.
2. **Two people, one talking to the robot.** One commit can hold both voices, with no speaker labels.
   *What I take from it:* the same. The model sees one line and judges it whole. Not claimed.
3. **Talking over the robot.** In Voice2's synthetic mixes Scribe lost "Stop." when the robot's voice leaked into the mic at a tenth of the person's level or more.
   *What I did:* the recordings mark every frame for whether the robot was talking. In those frames the mic is at 21 to 35, quieter than the empty room, so the board's echo cancelling leaves about a hundredth of a near voice. That is the level at which Voice2's mixes still showed the person's words. So words spoken over the robot should mostly arrive. "Mostly" is as far as the evidence goes.

## What it said I had not looked into

- **A local speech signal.** The microphone board reports `speech_detected` and `focused_speech`. I have no recording of those flags and the room has no stand-in, so the design does not use them. They are the first thing to try on the robot if words over motor noise stay slow.
- **Rejoining a request split by a pause.** Measured above. It falls out of having one conversation: the first half is a line the model left alone, and the second half arrives next to it.
- **Ending the session in a noisy room.** The design has to say what "idle" means when the room is never quiet. Taken into document 4.
- **Claims about actions.** Voice2 said it had danced when it had not. In 16 requests to move, Luna called a tool every time, and told of a refused move it said so. What made Voice2 lie was structure: its words and its wheels belonged to different requests. Still to be watched in the scenes.
