# Implement a persistent brain for Bloop

Work in /Users/arlen/dev/robo-pet-brain-monitor on brain-monitor. This handoff is based on 18dc9ff. Read AGENTS.md and docs/brain/split-integration.md. Check the current diff first and keep unrelated work intact. Implement the following in small, independently tested commits. This is an incremental change to the working split brain.

## What success feels like

Ask Bloop to find a missing vacuum. Chat with someone else while Bloop searches. Ask about the weather. Neither conversation should prevent it from looking around. Say “actually, try the living room” and the next action should reflect that change. If Bloop gets stuck twice, it should recognize the second setback, avoid retrying the same thing indefinitely, and ask for useful help. A broken speech connection shouldn't erase what it was doing. When it finds the vacuum, it should tell you where, once.

The mission already succeeded on hardware. Preserve that. In data/voice-recordings/2027-01-01-152545.json and the matching .log (local, ignored), use the session from 15:17:46 to 15:24:23. The useful evidence is in notes, filtered by timestamp. Match generated text to actual playback. The cable was incidental.

- 15:19:44. A trip failed. Jev requested an explanation and speech started about 1.4 seconds after failure. Keep this capability.
- 15:20:34. A weather search and physical work overlapped. Keep both moving.
- 15:20:51–15:21:04. Five distance checks, same zero reading. Jev repeatedly returned stuck and quiet. The person had to ask. A new failure deserves a fresh decision even on an old job.
- 15:22:36 and 15:23:47. Ready steps waited over six seconds during apparent side conversation. At 15:22:52 a real change of plan needed to hold the old step. These are different cases.
- 15:24. Two interrupted prefixes before the successful answer. Count what was heard.

## Design decisions

Brain owns commitments, current evidence, pending reports and the decision to act. A conversation attaches to it. Jev can make timely decisions that change execution directly. Luna can talk and use tools. Terra can work and communicate findings. Keep those as useful defaults. No extra approval turn through Luna for a decision Jev can execute. No requirement to route exact timing, explicit stop or hardware interlocks through a model.

Start with existing Brain, Intention, Monitor and Conversation. Use direct calls and small records. No event bus, new framework, persistence database, parallel rewrite or generic model router. Persistence means the life of the service. Leave long-term memory, personality, emotions and new navigation algorithms out of scope.

Keep voice3 as the service default and fallback throughout implementation. Maintain plain (split without Jev), monitor (live) and rehearsal shadow (observe only). Plain must work without a Jev key. Do not change deployed services, push, run paid evaluations or move the robot as part of this coding handoff. Hand back test instructions for those steps.

## 1. Make commitments reliable

Start in src/brain/mind.py, especially update, run, pursue and suspend. Reproduce each bug in tests/test_brain.py before fixing it. Exercise the actual path from Conversation when the bug involves dispatch.

- Separate a job's identity from the timestamp of the words that prompted it. A turn can cancel A and start B, or start A and queue B. Keep source timestamps for attribution. Match repeat starts against the specific assignment, including monitor rescues. An explicit distinct queue after A must survive. Preserve “describe it, then go”, fragment and late duplicate tests. Check what instructions each worker actually receives. Don't give B the entire cancelled job as its instructions.
- Preserve the relationship named by queue. Today the number is checked then discarded. Distinguish dependent work (“go there, then inspect it”) from independent errands (“even if that fails, do B”). Prefer one worker goal for a single sequence. For queued jobs store the predecessor and the needed condition. A paused predecessor doesn't count as completion. If a prerequisite fails, tell the person what remains undone. Allow an explicitly independent errand to proceed after a failure. A new, unrelated request while paused must be assignable without resuming the paused work. Global stop still cancels everything.
- Count active time only. Preserve existing long-trip behavior deliberately and test it. Investigate the current reset of task.since on every navigation. On a transient planning failure retry once from the same evidence, discarding any partial plan. Never replay an already dispatched movement. On exhaustion report an incomplete job with the last useful finding and reason.
- Distinguish stop, loss of hearing and goodbye in src/voice3/conversation.py. Halt motion immediately on lost hearing. Pause work, keep evidence and retain a concise explanation for reconnection. Explicit stop cancels and invalidates outstanding starts, speech and worker plans. Goodbye pauses unfinished work. Default to requiring an explicit resume after goodbye or hearing loss. No spontaneous driving on wake.
- Separate exact spoken reminders from scheduled work. Keep spoken timers fast. For “check the stove in ten minutes”, store the requested action and due time, support cancellation and reuse the existing timer wake path. At expiry submit the explicit request once through normal job admission with hearing available. Respect intervening stops, cancellation and conflicting work. A reminder saying “check the stove” must never become a physical instruction. Finish cross-session wiring in step 2.

Exit when two errands have two observable outcomes, a repeated request cannot double-launch, and a transient failure or pause cannot silently consume the job. Test with fake time and scripted model/tool outcomes.

## 2. Give the brain the service lifetime

Trace src/robot_voice3.py from listen_for_wakes through session, src/brain/session.py, Brain.listen/detach/run and the rehearsal entry points. The current session.connect captures a per-session client, worker and wheels. Merely retaining the Brain object will leave stale resources.

- Construct the split brain once inside the service's running event loop. Run its existing loop once across wakes. Supervise it and close its clients at service shutdown. Keep per-session audio, mouth, ears and conversation scoped to the session. Reuse service-owned worker resources or explicitly rebind them on attach. Verify config refresh and log recording still work on wake two.
- Split detach from cancellation. Detach releases references and obsolete conversation checks. Keep commitments, evidence, timers and undelivered findings. Don't let the loop start pending movement while detached. Body observation can continue. Avoid carrying a closed mouth, old callbacks or a dead client's pending calls into the next session.
- Respect the existing ten-minute conversation reset. Expire old chat without destroying a paused job's origin, instructions or pictures. Keep completed history bounded. Avoid filling an idle log with telemetry. Keep the existing timer wake mechanism as the single wake path.
- Use the same lifecycle in scripts/voice_rehearsal_engine.py and scripts/voice_rehearsal.py. Add a service-level test in tests/test_robot_voice3.py with two real attach/detach cycles and fake I/O. A hand-built Brain surviving a unit test doesn't demonstrate service persistence.

Exit when a second wake can accurately answer “where were we?”, a timer survives the gap exactly once, and a pre-goodbye action never fires on its own. Test a long idle gap, hearing failure, shutdown and a fresh unrelated request.

## 3. Give Jev decisions that matter

Work in src/brain/monitor.py, attention.py and mind.py. Split Monitor.check into gathering judgments, choosing an action from the answers and current evidence, and applying it. Keep the choice readable and directly testable. Log the event, relevant job, judgment, action or reason for declining, and observable consequence.

### Attention while working

Brain.hearing currently clears free for almost every partial. Monitor.hear normally starts with a four-second delay. That path cannot solve the six-second holds.

- On meaningful new speech during a job, let Jev judge promptly alongside transcription and Luna. Ask whether the next physical step may proceed, should wait for a possible instruction, or requires reconsideration. Use the current job, proposed action if available, recent playback and speech, and the actual words so far. Avoid one call per token. Recheck when a fragment changes meaning. Quietness is evidence only.
- Permit continued work on clear background speech and independent questions even while the person is still talking. Keep listening and ordinary conversation independent. Explicit stop stays immediate. Hold a plausible correction until resolved. A later “actually, stop” overrides an earlier continue. On missing or uncertain judgment use the existing conversation path without an indefinite wait.
- Preserve an already computed step across an unrelated question. Discard it on revision, cancellation or a changed prerequisite. Log hold start, release, reason and whether the step ran. Shadow must never affect dispatch.

### Events and recovery

- Let meaningful body changes, job failures, lack of progress and due work open a decision without fabricating a human utterance. Feed these directly from observe_body, tool completion and timer expiry. Retain exact cue delivery and hardware rules. Judge whether attention or additional work is needed where there is a choice. A battery change before the first utterance should be representable.
- Track a continuing setback against its job. A failed route and matching sensor block can describe one problem. Repeated unchanged readings belong together. Clearance followed by a new block is a new problem. Don't reset the whole history on every sensor fluctuation or let a previous announcement mute every subsequent failure.
- Give Jev the latest evidence, progress since the setback, elapsed time, actions attempted, what the person has actually heard and whether they can help. Let it choose to continue, wait for changed conditions, request a materially different plan, explain, or ask for help. Make the choice affect dispatch or delivery. If reconsidering, send Terra the failed approach and changed constraint. Measure what Terra does next. Avoid “think again” loops. A temporary block during successful recovery needn't cause chatter.
- Separate “hang on” from suspension of the entire monitor. Defer the relevant speech or work while still observing setbacks. An unrelated voice cannot release a deliberate hold. Track a cancellation and a new question independently, including “forget the kitchen, what's the weather?”

### Fix discarded decisions

- Replace global latest-utterance invalidation with checks against relevant evidence. A cancellation, revision or now-delivered answer must invalidate a stale intervention. TV chatter shouldn't erase a job judgment. Verify both with a delayed fake judge.
- A failed or missing judgment isn't a completed check. Retry with bounded backoff. After repeated failure leave normal work intact and make unresolved requests visible for ordinary handling. A low-confidence start can still lead to clarification. Avoid silently retiring an open obligation after two identical checks.
- Resolve “that one” using roughly eight recent human/robot messages, the job and relevant evidence. Carry that context through a rescued start to the worker. Preserve the rule that a fragment can't borrow authorization from a later instruction.
- Keep immediate delivery for due cues and explicitly requested results. Remove unreachable promotion logic for those results. Keep Jev's discretion for unsolicited updates and recovery, and check whether promotion still serves other tool results before deleting it.

Exit when deterministic tests show decisions changing actual work and speech. Include no speech before a body event, a recurring block, unchanged readings, delayed replies, a failed provider call, ambiguous speech, mixed cancellation and a paused job. Verify decisions using observed effects, not just emitted labels.

## 4. Let the worker report progress and make context useful

- Add a small tell tool alongside finish in src/brain/mind.py. Terra supplies a milestone or finding and keeps working without waiting for Luna. Use the existing delivery path. Luna can phrase it naturally. Preserve direct, timed wait cues. Carry the job identity and what has already been heard through interruption and completion. Handle “tell me when you arrive, then look around” even if the search finishes while the arrival message is playing.
- Distinguish an intended report, queued speech and actual playback. Use Mouth's sounded prefix. Reissue only missing information when still relevant. A person asking a question mid-report should get an answer without hearing a full restart. Stop clears obsolete delivery. A session ending before playback must leave a pending finding available next wake.
- Trace Brain.act, state, deliver and Conversation.render/ask. Keep complete tool evidence with the job for inspection. Give Luna a compact current state, important changes and each result once. Remove duplicate progress and result injections. Keep enough history for a follow-up about a finished job. Ensure completed to-do lists retire in split mode without relying on the legacy in_flight check. Check that a side question can't retire a live list.
- In Brain.pursue replace replaying every historical photo with recent useful views plus references to earlier evidence. Keep a compact record of areas checked, pose, image IDs, useful findings and remaining coverage. Let Terra retrieve an older picture when relevant. Preserve starting position and original directions. Don't infer that an area was searched successfully just because the head moved. A second photo at the same angle can be justified after motion or a changed scene. Avoid an arbitrary ban on repeat angles.

Exit when a scripted longer search keeps model input bounded as photos accumulate, can recover an early clue and return home, and an interrupted milestone is delivered without repeating completed information. Inspect actual model inputs in tests. Check earlier timer, pose, lookup and job-result regressions.

## 5. Verify and hand back

Run focused tests after each commit and the following from the worktree with the project environment active. Record failures and skips, including pre-existing ones.

~~~sh
python3 -m unittest tests.test_brain tests.test_execution_monitor tests.test_robot_voice3
python3 -m unittest tests.test_voice3_conversation tests.test_voice3_mouth tests.test_voice3_tools tests.test_voice3_rehearsal tests.test_redeploy_robot
python3 -m unittest discover -s tests -p 'test_voice3*.py'
git diff --check
~~~

Use deterministic fake model responses and controlled timing for the behavior above. Include a test through normal conversation dispatch for any ordering claim. Calling next_result directly can pass while the real queue never reaches it. Keep tests that protect intended behavior. When replacing a test that codifies a broken behavior, explain the changed contract in the commit.

For the next operator, supply exact rehearsal commands, full scenario paths, runtime and estimated cost. Reuse the existing harness. Keep the first live check short. Run these after authorization.

| Scenario | Evidence to inspect |
|---|---|
| Multi-room search, side conversation, weather, then a genuine redirect | Work continues through asides. Weather answered during work. No action from the superseded plan. One final location. |
| A brief obstruction, clearance, then a persistent obstruction | No chatter for a self-clearing block. A useful explanation or changed approach on recurrence. No silent repeated polling. |
| Arrival report, inspection, interruption and a timed cue | Arrival reported before completion when possible. No duplicate facts. Measure audible cue against its deadline and record overlapping human speech. |
| Goodbye, wake, explicit resume, then a hearing outage | Evidence survives. No automatic restart. Person learns what happened. |

Use plain and monitor on the same inputs where a Jev effect is in question. Compare user-visible outcomes, useful actions enabled, unnecessary holds, repeated work, lost obligations, speech actually heard and model usage. Separate intervention effects from ordinary model variation. No classifier contest against Luna, no rules tailored to the RoboVac transcript, no full-suite paid tournament. Use at least one fresh variation with normal-volume background speech and a quiet direct request.

Then request a supervised hardware check using the same behaviors. Leave Voice3 selectable until the operator confirms the split is ready to replace it. Retire the old path in a separate follow-up only after that decision. Preserve plain mode and the shared robot/rehearsal wiring.

Return commit IDs, test counts, a short explanation of behavioral changes, any unverified decisions, and the next operator's commands. Give absolute paths for plans, reports and evidence. Never represent scripted outcomes as live Jev or hardware results.
