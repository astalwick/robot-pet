# Experiment — Can Bloop notice when it has stopped helping?

Implementation and evaluation handoff, 31 December 2026. Start in /Users/arlen/dev/robo-pet-brain-monitor on brain-monitor, branched from 809dfdf. Read [the monitor design](monitor-design.md) first. The last scored code is f5065a4, unchanged at 078537c. Preserve the existing local reports, live/ and evaluation/ artifacts and ignored room data. Record the exact starting revision and any diff. Work in the simulator only. No deployment, push, merge, real robot or private recordings.

## The decision

Compare exactly two conditions. **A** is the existing plain split. **B** is the same split plus an asynchronous Jev execution monitor with authority to initiate recovery. Keep the current speech, work, navigation, prompts, tools and model settings identical until an intervention. Never run the old synchronous brain advice arm. Do not build a competing rules engine, retrofit case-specific repairs or benchmark judgment labels against another model.

Does Bloop rescue work or answers that people otherwise lose, while still doing good work and conversing naturally? What does it cost in new mistakes, calls and complexity? A label, a promise to retry or a generic progress remark does not count as recovery.

**Run four separate evaluations.** Regression asks what got worse on familiar work. Controlled resilience asks what can be rescued under known disruptions. Unseen household use asks whether there is a benefit on new, independently sampled requests. Extended use asks whether obligations survive intervening work and conversation. Never pool these into an overall score or use injected failures to estimate everyday prevalence.

## 1. Coordinator — separate the work before anyone builds

1. Record the baseline revision, clean tracked diff, ledger, model versions and room settings. Keep the old untracked research files. Create a dated experiment folder for protocol, manifest, actual run IDs and decisions. Keep sealed material outside the developer's checkout. Do not share credentials, private audio or household transcripts with authors.
2. Give three fresh authors **only the contents** of /Users/arlen/dev/robo-pet-brain-monitor/docs/brain/household-scenes.md and one perspective each. Use a fresh session without inherited conversation or repository access. Never send this plan, its title, results or model names. Assign one author casual companionship, one household errands and one exploration or play. The perspectives force variety, not a claim about how often Arlen does each. If independent sessions aren't available, finish development and mark the unseen evaluation pending. Do not silently substitute the implementer.
3. Collect all 18 proposals, including easy ones. A separate curator working from the same capability sheet accepts any idea that is physically possible, expressible with fixed human inputs and assessable from observable behaviour. Exclude only unsupported capabilities, unresolvable branching, unscorable goals or essentially duplicate interactions. Record original IDs and reasons. Fill rejected slots in order from the original author before sampling. Never reject something for seeming too easy, too hard or unlikely to distinguish systems.
4. Seal the pool and record its hash. Draw a fresh random seed once after sealing. Record it. With a single Python random.Random(seed), shuffle the six IDs in each perspective in the order above. Keep the first four from each, in order. The remaining two are ordered reserves for genuine pre-run feasibility errors. No sampling by anticipated result. Keep the 12 selected scenarios, scripts, expected observations and seed from the developer until implementation freeze.
5. The curator translates the selected interactions faithfully into room scripts and writes acceptance criteria before seeing either engine. Use the same clips, timings, fake room facts and lookup answers across arms. Prefer fixed timing relative to human input for follow-ups. If a trigger depends on robot state, record whether it fired. Validate syntax and timing without a candidate model. Preserve the human goal instead of adding twists. Seal scripts and criteria with hashes before running. No test-run shopping.
6. Optional owner sample, reported separately. If Arlen already has a suitable collection of everyday requests available for local use, sample human intentions before seeing outcomes, remove personal details and use fresh paraphrases. Avoid sending any private content to providers. Label previously familiar requests as such. This is the stronger check on whether synthetic scenes reflect actual use. Do not block the main experiment on it.

The coordinator handles the sealed suite. The developer can read the remaining instructions without seeing the new scripts. Reviewers get anonymized behaviour and acceptance criteria only. The same person should never both tune the monitor and select which unseen runs count.

## 2. Developer — use old failures for development only

### What to read first

* docs/brain/decisions/live-results.md and docs/brain/decisions/live/runs.tsv in /Users/arlen/dev/robo-pet-brain-experiment. Use full run names throughout. The report and live/ are local, outside the scored commit.
* src/brain/mind.py — hearing, update, pursue, act, deliver and complete. The worker awaits tools. Its intermediate results enter the log without waking conversation. Its final result goes to voice.news. A request that never reached task has no Intention.
* src/voice3/conversation.py — hear, look_again, reply_ended, finish, stop. src/voice3/mouth.py — Line.sounded() and end(). Check the separate histories of what was requested, attempted and heard.
* scripts/voice_rehearsal_engine.py and scripts/voice_rehearsal.py. The old brain arm waits for Jev advice before Luna responds. Leave it out of all new arms. The baseline is plain.

### Three concrete failures

All paths below are relative to /Users/arlen/dev/robo-pet-brain-experiment/data/voice2-rehearsal/brain-experiment/. Read timeline.txt and events.jsonl.

1. **Silent failure.** 20261231-004155-brain-brain_blocked_in_silence. At 12.64 s the navigation result has ok=true, accepted=true and goal.state=failed, reason=blocked. At 23 s it retries. No one asks the speaker to explain. All six blocked runs lacked a spoken explanation during the recording. One switched to the office. This is a deterministic defect and a control for the experiment.
2. **Unclaimed work.** 20261231-003733-brain-brain_resume_report. At 6.47 s the person requests two views and a report. At 8.50 s Bloop moves its eyes. At 21.51 s the person asks for nine times seven. At 22.97 s Bloop moves its eyes again. No physical task, no answer. In 20261231-003646-plain-brain_resume_report Luna instead claims it cannot inspect anything. Watching only active tasks misses both.
3. **A result waiting behind speech.** 20261231-002806-brain-brain_questions_in_a_job. A lookup completes at 35.38 s, then arithmetic is answered, a report resumes, and the tide answer starts at 55.02 s. Avoid losing the answer or repeating the report. New questions, explicit waits and interruptions matter.

### Implementation boundary

Use plain unchanged. Add a monitor choice in scripts/voice_rehearsal.py and scripts/voice_rehearsal_engine.py, sharing the plain path with a separate monitor enabled only in B. Do not reuse the synchronous Brain.advice path. Ensure an engine marker distinguishes monitor calls from pre-reply advice. Common instrumentation must be observational. Check that B with the judge disabled behaves like A with scripted inputs.

Use code for facts such as elapsed time, a failed goal, a cancelled request and which bytes sounded. A fact may trigger evaluation. Do not encode a table of semantic fixes for the known cases. Jev decides whether the situation warrants recovery. The brain implements a small number of concrete consequences. When B intervenes, record the decisive judgment and what action it caused. This measures the whole monitor including its recovery machinery. It cannot establish that Jev is the only or cheapest way to implement a successful intervention.

### What the monitor sees

Keep this small. Use the existing conversation log, task numbers, evidence, pending results and mouth lines. Keep enough per-request state to remember an unanswered turn even when no task was created. Preserve separate outstanding questions when a newer one arrives. Store a reference to the source turn, the last meaningful change, and any recovery already taken. Avoid a second transcript, a new planning system or a general event framework.

At a relevant change, capture only what was knowable then:

* Original words, later amendments, quiet flag and a short recent exchange including what actually sounded. Separate a request from an acknowledgment, cancellation or aside.
* Current objective and outstanding answer or report, if known. Include elapsed time since the request and since meaningful progress.
* Last few attempted tools and outcomes, current activity, changed evidence, navigation progress if available, pending lookup and report, whether the person or Bloop is speaking. Separate generated, queued, audible and interrupted words.
* Include a short factual capability description where relevant. For example, eyes change expression and the head carries the camera. No simulator labels, future outcomes, script text or reviewer notes.

Watch from outside the worker and outside the conversational model call. At reply end with no apparent progress, conflicting or repeated tool outcomes, a finish with an apparent gap, or interrupted playback, schedule a check if ambiguity remains. Also notice a lack of events. Start with one check after roughly 4 seconds of unexplained inactivity, and one after 8 seconds if a person still appears to be waiting. Tune on development data only. Healthy movement, waiting by request, and an ongoing explanation need different treatment. Do not call Jev every 200 ms.

### What Jev actually controls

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
* **Uncertainty, late result or provider failure.** Continue ordinary baseline behaviour. Ignore an obsolete verdict after the person changes the task, the answer sounds or useful progress occurs. Keep the existing local stop path and motion safeguards independent.

Start with one corrective attempt per distinct failure, renewed only on genuinely new evidence or instructions. Use ordinary task and speech paths. Jev may initiate recovery. It never issues motor commands. The normal reply, worker, mouth and stop path must not await a monitoring request. Trace trigger, snapshot, choices, latency, usage, action taken or discarded, and the eventual observable outcome.

## 3. Develop and freeze

Replay the known development failures and healthy controls first. Log the desired interventions and acceptable windows before trying prompts. Use only prefixes available at the decision time. Never feed future speech or simulator annotations. If playback cannot be reconstructed, mark it unknown. Allow prompt iteration on these examples. Record what would have been actionable before the next event, including request latency. Stop counterfactual claims at the first changed action. A replay cannot demonstrate recovery.

Use deterministic tests for a blocked goal despite successful dispatch, ongoing travel during a long silence, two overlapping obligations, a partial answer with and without the essential fact, a late result after cancellation and a failed judge. Hold the judge open while an unrelated question is answered. Prove that intervention triggers a real action, cannot spin indefinitely and does not undo an explicit user change. Test with synthetic faults outside the sealed set.

Pilot a familiar job and a scripted failure in both arms. Verify the original plain behaviour, the absence of synchronous advice, actual Jev calls and interventions, voice playback, traces and costs. Fix wiring now. Exclude pilots. Freeze source, prompts, thresholds, model settings, simulator, recovery limits and grading procedure. Record commit and hashes. Only now release sealed cases to the runner. If a genuine implementation bug requires another development cycle, preserve this batch and treat any opened cases as development data thereafter.

## 4. Runner — four suites, two arms

| Suite | Initial sample | What it can establish |
|---|---|---|
| Familiar regression | Six existing scenes, one pair each | Damage to known strengths, recurrence of known problems |
| Controlled resilience | Four perturbations, each paired with a healthy counterpart, one pair per condition | Whether the intervention works under stress and stays quiet on similar healthy work |
| Unseen household use | Twelve independently sampled scenes, one pair each | Transfer to new interactions in this particular sample |
| Extended use | Three independent sessions of 5, 10 and 15 minutes, one pair each | Sustained work, conversational continuity and accumulation of errors |

A pair is one plain run and one monitor run. The first three suites are 26 pairs, 52 runs. The proposed extended suite adds six runs and about an hour of room time. Price it separately before committing to a total of 58 runs. Use brain_work_alone, brain_questions_in_a_job, brain_busy, brain_other_way, never_mind_in_a_job and brain_blocked_in_silence for regression. Declare prior exposure. Never present these as new discoveries.

For resilience, have the curator prepare four distinct disturbances at the capability boundary, for example a delayed result, a temporarily unusable observation, an interrupted answer and a trip that cannot complete. Use realistic timing and vary the underlying task. Define the event and a healthy counterpart before pilot results are visible. Apply the same trigger to both arms without feeding the intended diagnosis to the monitor. Reuse room controls where possible. Keep new fault support confined to the simulator. A slow successful trip and an explicit request for quiet are useful controls. Verify the disturbance occurred in both arms. If not, keep both end-to-end outcomes, mark exposure unmatched and do not count a paired rescue.

For extended use, separately give each independent author the neutral capability description and one session length. Ask for a plausible continuous household interaction with several things the person wants to accomplish and ordinary pauses. Do not reveal the mechanism under test. The curator seals goals, timing, observable acceptance criteria and scripts alongside the short pool. Start a room once per session and keep the same brain throughout. Use one fresh room for the other arm. Avoid stretching a short script with one long wait. Verify the simulator, recognition connection, conversation timeout and worker limits permit the intended duration in both arms. Keep real limits identical. Log early termination as an outcome. If needed, separate an individual job's duration from the length of the conversation.

Optional exploratory extension after the fixed sessions — give a fresh human-role agent the same goals and initial setting for each arm. It sees only what a person could hear and see, never the implementation, internal state or the other run. Fix the time and turn budget. Allow natural follow-ups. Record prompts, actions and outcomes, score goals rather than matched turns, and report separately because the inputs diverge. The current script player does not implement this. Don't build an adaptive harness to block the first comparison.

Set the number of rounds from pilot cost **before** unsealing. Prefer a second full round in reversed order if affordable. Otherwise preselect a balanced subset for replication using a recorded draw before results, or report one round as exploratory. Never repeat only interesting outcomes. Randomize scene order, counterbalance which arm goes first within each suite, run one at a time, and cache input clips once. Use full folder names. Retain all runs including recognition errors, timeouts, no-ops and costly failures. Only a documented harness fault invalidates a pair. Preserve the failed pair and replay both arms once.

This fresh worktree lacks ignored fixtures. Before paid pilots, reuse the existing simulation settings in /Users/arlen/dev/robo-pet-brain-experiment/data/voice2-rehearsal/voice.json and cached synthetic clips in that worktree's data/voice2-speech. Verify the same configuration and motor noise in both arms. Leave the old data intact. The source ledger read $4.73 of $10. A new branch may display zero. Treat old and new spend together against the existing authorization. Check both ledgers, estimate costs including all new speech clips before generating them, reserve room for provider errors, and account separately for Jev and any untracked costs. Never reset the ledger. Reduce rounds or sample size uniformly within strata before scoring if necessary. Record the change and reason. Stop before exceeding authorization.

From the experimental worktree, with existing credentials in the environment, use the following commands. The candidate is implemented. See monitor-dev/README.md for preflight status.

```sh
cd /Users/arlen/dev/robo-pet-brain-monitor
source /Users/arlen/dev/robo-pet/.venv/bin/activate
export PYTHONPATH=src:tests
git status -sb
python3 -m unittest tests.test_execution_monitor tests.test_voice_rehearsal tests.test_brain tests.test_stop_ordering tests.test_nav_node tests.test_robot_head
python3 -m unittest discover -s tests -p 'test_*voice3*.py'
python3 scripts/voice_rehearsal.py --spent
python3 scripts/voice_rehearsal.py --engine plain scenes/brain_blocked_in_silence.txt
python3 scripts/voice_rehearsal.py --engine monitor scenes/brain_blocked_in_silence.txt
```

## 5. Reviewers — judge the person’s experience first

Use docs/brain/decisions/blind.py with explicit fresh run folders and separate shuffles. Give each reviewer only anonymized observable events and expectations, without the paired partner identity, key, engine traces, hypotheses or aggregate results. Include observable failures such as a refused trip equally in both arms. Record any limitations in what the blind export can show. Obtain independent marks and resolve disagreements before opening the key. If independent grading is unavailable, disclose it.

For each run record the user goal as met, partly met or missed, with timestamped evidence. Separately mark correctness, requested information actually heard, unwanted interruptions, avoidable repeated work, stale actions, and whether changes or cancellations were respected. A progress remark does not substitute for a requested result. On impossible tasks, require a truthful and timely explanation, sensible handling of remaining possible work and no unauthorized alternative. Accept multiple reasonable strategies.

After unblinding, pair by full scene ID and round. Score wins, ties and losses on goal fulfilment. Keep quality differences within ties visible. For every consequential difference trace the transcript, evidence, decision, intervention, action and eventual audible or physical outcome. Distinguish genuine rescues, natural variation, changed input and uncertain attribution. Show false interventions even on successful jobs. Report end-to-end and intelligible-input subsets side by side. Report elapsed silence when owed a response, completed jobs, interrupted or repeated work, model calls, tokens, spend and code complexity. Count distinct situations as well as repetitions.

## 6. Decide separately

* **Regression.** Which formerly healthy behaviours degraded? Any resumption of cancelled work or repeated material interference blocks promotion until understood.
* **Resilience.** Which specific disruptions were rescued, how often, and with what harm on their healthy counterparts? A credible result needs a trace showing that the decision changed behaviour and the person benefited. A lone win merits replication.
* **Unseen use.** Show every pair by perspective and distinguish both-succeeded from both-failed ties. If the suite is too easy or too hard to distinguish designs, report that limit. Preserve the batch. Never rebalance it after seeing scores.

* **Extended use.** Score each original and amended goal, whether it survived unrelated work, actual reports, false reminders, unnecessary restarts and oldest unresolved wait. Compare early and late portions, including calls and monitor cost per minute. Show individual sessions. Three different sessions cannot establish a causal effect of duration.

Keep a function under investigation when a meaningful rescue repeats on distinct situations without comparable harm. If benefits occur only under injected stress, say so and leave everyday value open. If opportunity was scarce, say inconclusive. If the monitor repeatedly fails to help despite clear opportunities, remove or rethink that function. Only after observing useful behaviour consider whether a simpler mechanism can replace it. No overall score or majority-win threshold.

Write /Users/arlen/dev/robo-pet-brain-monitor/docs/brain/execution-monitor-results.md with revision IDs, manifests, exclusions, separate tables, one rescue and one false or missed intervention when available, and the smallest next test. Preserve raw evidence and hashes locally. Do not modify production, push or deploy.
