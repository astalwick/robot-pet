# Experiment — Can Bloop notice when it has stopped helping?

Implementation and evaluation handoff, 31 December 2026. Start in /Users/arlen/dev/robo-pet-brain-experiment on brain-experiment. The last scored code is f5065a4, unchanged at 078537c. Preserve the existing local reports, live/ and evaluation/ artifacts and ignored room data. Record the exact starting revision and any diff. Work in the simulator only. No deployment, push, merge, real robot or private recordings.

## Decision to earn

Can an inexpensive process watching execution independently rescue a request the robot would otherwise lose, without interfering with good work or conversation? Would straightforward rules do as well?

A win is something the person hears or the robot actually accomplishes. A correct diagnosis, another progress remark, an extra model call or a lower classifier latency earns no credit on its own. Do not benchmark Jev against Luna. Do not put a classification in front of every turn. Do not change model routing, memory, vision, speculative speech or gaze in this experiment.

## What to read first

* docs/brain/decisions/live-results.md and docs/brain/decisions/live/runs.tsv in the existing worktree. Use full run names throughout. The report and live/ are local, outside the scored commit.
* src/brain/mind.py — hearing, update, pursue, act, deliver and complete. The worker awaits tools. Its intermediate results enter the log without waking conversation. Its final result goes to voice.news. A request that never reached task has no Intention.
* src/voice3/conversation.py — hear, look_again, reply_ended, finish, stop. src/voice3/mouth.py — Line.sounded() and end(). Check the separate histories of what was requested, attempted and heard.
* scripts/voice_rehearsal_engine.py and scripts/voice_rehearsal.py. The old brain arm waits for Jev advice before Luna responds. Leave it out of all new arms. The baseline is plain.

## Three concrete failures

All paths below are relative to /Users/arlen/dev/robo-pet-brain-experiment/data/voice2-rehearsal/brain-experiment/. Read timeline.txt and events.jsonl.

1. **Silent failure.** 20261231-004155-brain-brain_blocked_in_silence. At 12.64 s the navigation result has ok=true, accepted=true and goal.state=failed, reason=blocked. At 23 s it retries. No one asks the speaker to explain. All six blocked runs lacked a spoken explanation during the recording. One switched to the office. This is a deterministic defect and a control for the experiment.
2. **Unclaimed work.** 20261231-003733-brain-brain_resume_report. At 6.47 s the person requests two views and a report. At 8.50 s Bloop moves its eyes. At 21.51 s the person asks for nine times seven. At 22.97 s Bloop moves its eyes again. No physical task, no answer. In 20261231-003646-plain-brain_resume_report Luna instead claims it cannot inspect anything. Watching only active tasks misses both.
3. **A result waiting behind speech.** 20261231-002806-brain-brain_questions_in_a_job. A lookup completes at 35.38 s, then arithmetic is answered, a report resumes, and the tide answer starts at 55.02 s. Avoid losing the answer or repeating the report. New questions, explicit waits and interruptions matter.

## Compare three conditions

| Arm | Behaviour |
|---|---|
| plain | Existing split unmodified, no Jev advice |
| rules | Same split plus the shared observations, deterministic fixes and recovery actions below |
| monitor | Identical to rules, plus independent Jev decisions at ambiguous moments |

The essential comparison is **monitor versus rules**. Plain tells us whether we fixed anything overall. Give both experimental arms the same tools, prompts, evidence, timers and recovery budget. Put the same recovery action behind either a rule or a semantic decision. Log the reason and the origin. No model-specific advantages. Keep the engine selection in the rehearsal harness.

## First build the useful rule baseline

1. At Brain.act, recognize terminal navigation failure from goal.state and reason or explicit refusal. Distinguish interrupted, superseded and cancelled trips. Wake conversation with the failed objective and actual evidence at the next conversational opening, without waiting for worker completion. Keep an unchanged retry from silently repeating the failed trip. Don't switch destinations without a reason grounded in the request. If recovery succeeds before speech, use the latest outcome. Don't narrate every tool error.
2. When an answer is ready, give it a turn before starting another long unsolicited report. Finish the current sentence and respect a new direct question. Preserve the remaining report. Use actual playback to identify wholly dropped lines. Avoid a second answer if it has already sounded.
3. Add cheap checks for an obvious camera request receiving only an eye command, a direct question left with no speech or work, and repeated identical failed actions without changed evidence. Use tool semantics and simple general cues. No scene phrases or special cases for particular test questions. Trigger the same recovery described below. A timer alone never means “say something”.
4. Freeze and test rules before measuring incremental benefit. If rules solve every candidate without regressions, document that and seek a genuinely ambiguous case before spending more.

## What the monitor sees

Keep this small. Use the existing conversation log, task numbers, evidence, pending results and mouth lines. Keep enough per-request state to remember an unanswered turn even when no task was created. Preserve separate outstanding questions when a newer one arrives. Store a reference to the source turn, the last meaningful change, and any recovery already taken. Avoid a second transcript, a new planning system or a general event framework.

At a relevant change, capture only what was knowable then:

* Original words, later amendments, quiet flag and a short recent exchange including what actually sounded. Separate a request from an acknowledgment, cancellation or aside.
* Current objective and outstanding answer or report, if known. Include elapsed time since the request and since meaningful progress.
* Last few attempted tools and outcomes, current activity, changed evidence, navigation progress if available, pending lookup and report, whether the person or Bloop is speaking. Separate generated, queued, audible and interrupted words.
* Include a short factual capability description where relevant. For example, eyes change expression and the head carries the camera. No simulator labels, future outcomes, script text or reviewer notes.

Watch from outside the worker and outside the conversational model call. At reply end with no apparent progress, conflicting or repeated tool outcomes, a finish with an apparent gap, or interrupted playback, schedule a check if ambiguity remains. Also notice a lack of events. Start with one check after roughly 4 seconds of unexplained inactivity, and one after 8 seconds if a person still appears to be waiting. Tune on development data only. Healthy movement, waiting by request, and an ongoing explanation need different treatment. Do not call Jev every 200 ms.

## What Jev actually controls

Use src/brain/attention.py for the client, with dedicated monitoring questions. Evaluate independent questions together against the same snapshot. Start with these distinctions and refine them on development prefixes.

| Decision | Choices worth distinguishing |
|---|---|
| Is anything still owed to this person? | Work never taken up, answer missing, material part missing, satisfied, withdrawn, unclear |
| How does current activity relate to the request? | Useful progress, legitimate wait, irrelevant action, repeated failure with no new evidence, no activity, unclear |
| Does the person need the floor back? | Deliver an available result, explain a material obstacle, ask for a decision, leave quiet, unclear |

Map decisions to executable consequences in ordinary code. The experiment fails by design if the output is merely appended to a normal Luna prompt.

* **Unclaimed request or wrong capability.** Reopen the original turn once with the unfulfilled requirement and observed mismatch. If visual inspection was explicitly requested and only expressive movement occurred, route to physical planning. Preserve the person's exact words. If the objective is ambiguous, ask one focused clarification instead of guessing.
* **Useful progress, deliberate quiet, or withdrawn request.** Leave it alone. A newer user stop, pause, change of objective or goodbye overrides any outstanding decision.
* **Repeated unproductive work.** At the next action boundary, withhold the redundant step and request one changed plan using the failed attempts. If no useful alternative exists, explain what remains unresolved. Never restart work that was cancelled.
* **Answer owed or partially heard.** Move the existing result or missing fact to the next suitable opening. Do not run the lookup again. If no result exists and the request was dropped, request an answer using the original turn. Do not cut the person off or restart the entire report.
* **Uncertainty, late result or provider failure.** Leave the rules in control. Ignore an obsolete verdict after the person changes the task, the answer sounds or useful progress occurs. Keep the existing local stop path and motion safeguards independent.

Start with one corrective attempt per distinct failure, renewed only on genuinely new evidence or instructions. Use ordinary task and speech paths. Jev may initiate recovery. It never issues motor commands. The normal reply, worker, mouth and stop path must not await a monitoring request. Trace trigger, snapshot, choices, latency, usage, action taken or discarded, and the eventual observable outcome.

## Stage 1 — Replay before building the full integration

1. Write expected outcomes and acceptable windows before reading model decisions. Use the three examples above for development. Add healthy trips, active exploration, self-correction, cancellations, acknowledgments, deliberate waits, third-party speech, a quiet direct request, and an interrupted answer whose essential fact was already heard. Keep scene families together. Reserve fresh paraphrases and combinations for a sealed test. Prior published runs are development evidence.
2. Advance through events in order, including timer deadlines during silence. Reconstruct partial playback conservatively. A timeline may reveal the complete future sentence. Never feed the unseen suffix to the monitor. Where the old recordings cannot establish state, mark it unknown or use a deterministic fixture. Keep real API latency distinct from replay time and check whether the judgment could arrive before the next action.
3. Compare terse and evidence-focused Jev questions on development cases. Inspect wrong interventions as carefully as missed rescues. Permit a revision, then freeze the prompts, model, thresholds, rules, examples and scoring before opening held-out results. Preserve all outputs. Compare policies by the interventions they enable. No Luna classification benchmark.
4. Stop at the first counterfactual intervention in each replay. Later history is evidence of what originally happened only. Move to live tests if the monitor identifies timely useful opportunities the rules miss in at least two distinct situations without systematically interrupting healthy work. Otherwise explain where it failed and stop. Replay alone cannot prove a rescue.

## Stage 2 — Deterministic tests and live comparison

Write local tests with controlled time and scripted outcomes. Include a blocked goal despite successful dispatch, motion still progressing after eight seconds, an eyes-only response to a visual request versus a genuine expression request, a valid retry after changed evidence, two outstanding questions, partial speech with and without the important fact, a delayed judgment after cancellation, and a failed monitor request. Prove independent processing by holding a worker or judge open while an unrelated question is answered. Verify the recovery changes a call or its scheduling, and cannot repeatedly trigger itself.

Use the existing room with simulated output, search and motion. Add a small set of repeatable faults at the same point for every arm. Inject the bad event, never the desired detection. Examples include a worker returning completion after missing one requested observation, a stalled attempt that keeps emitting irrelevant progress, and a speakable result displaced by another report. Pair each with a convincing healthy lookalike. Keep forced faults separate from naturally occurring failures. Check the injection actually happened.

Run brain_blocked_in_silence, brain_in_the_way, brain_resume_report, brain_questions_in_a_job, brain_other_way and never_mind_in_a_job plus matched new cases. Include a long productive trip and a request to wait quietly. Ensure the blocked trip was underway, the interrupt overlapped speech and the room stayed open long enough for recovery. If these did not happen, report the missing opportunity. Do not silently turn a miss into a pass.

From the experimental worktree, with existing shell credentials and fixtures, use the following commands. The rules and monitor engine options below must first be implemented.

```sh
cd /Users/arlen/dev/robo-pet-brain-experiment
source /Users/arlen/dev/robo-pet/.venv/bin/activate
export PYTHONPATH=src:tests
git status -sb
python3 -m unittest tests.test_brain tests.test_stop_ordering tests.test_nav_node tests.test_robot_head
python3 -m unittest discover -s tests -p 'test_*voice3*.py'
python3 scripts/voice_rehearsal.py --spent
python3 scripts/voice_rehearsal.py --engine plain scenes/brain_blocked_in_silence.txt
python3 scripts/voice_rehearsal.py --engine rules scenes/brain_blocked_in_silence.txt
python3 scripts/voice_rehearsal.py --engine monitor scenes/brain_blocked_in_silence.txt
```

Run a pilot triplet, check actual engine markers, log files and spend, then freeze the implementation. Exclude pilots. Rotate order across three rounds per scenario, one room at a time. The recorded branch ledger was $4.73 of $10 when this plan was written. Check it again, never reset it, and budget separately for Jev and clips. Scale down before exceeding the remaining authorization. Keep full run IDs, failures, model settings and commands. No production modifications.

## Score the experience

Use docs/brain/decisions/blind.py with explicit fresh run directories. Review audible lines and physical outcomes before opening model traces. Keep the key separate. Record whether independent review was available. Verify actual failed trips against events. Never reveal the arm through monitor events. Score both end-to-end outcomes and the subset with intelligible transcripts.

For each scenario define completion before the run. A blocked trip requires a truthful explanation at the next conversational opening and no unauthorized destination. A dropped inspection requires the actual views and accurate findings. A missing answer requires the requested fact. “Still working” earns no rescue. Record time from the first point a response was owed to the first meaningful audible response, excluding an explicit request for quiet when judging a missed deadline.

Report paired wins, ties and losses with raw counts by scenario, missed rescues, false interruptions, repeated speech or work, cancelled jobs resumed, wasted calls and added cost. Include normal job quality and conversational responsiveness while recovery runs. Log whether an intervention came from a rule or a Jev decision and whether it arrived in time.

**Suggested decision rule to freeze before the live batch.** Keep a Jev function for further testing only if monitor beats rules in at least two of three matched rounds in each of two distinct failure families, with a trace showing the extra intervention, no repeated new failure in healthy controls and no violation of an explicit stop or cancellation. Separate a gain confined to injected faults from a natural win. If only rules improve on plain, keep the rules. If opportunities are too rare, call it inconclusive. Do not generalize a negative result to all uses of Jev.

Write the outcome to /Users/arlen/dev/robo-pet-brain-experiment/docs/brain/execution-monitor-results.md. Include one successful intervention and one missed or harmful one traced from evidence to audible outcome when available. State what can be removed, what is worth retaining and what evidence would change the verdict.
