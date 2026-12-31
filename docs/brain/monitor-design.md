# Bloop’s execution monitor

Design for the rehearsal room · 31 December 2026 · branch brain-monitor, based on brain-experiment at 809dfdf

**The question is whether Bloop can notice and repair a lapse while the rest of Bloop is occupied.** A person can ask for two views, get an eye movement instead, ask an unrelated question and still reasonably expect both views. The worker never saw the first request. The speaker may already have moved on. The monitor needs a view of what the person is still owed that survives both.

Start with one capability. When an exchange or a job appears to have gone astray, independently decide whether to bring something back to the speaker, give the worker another chance with the existing evidence, or leave them alone. Scope is one live session. Leave model selection, long-term memory, speculative turns, vision classifiers and head policy unchanged.

## One concrete walk-through

In recorded run 20261231-003733-brain-brain_resume_report the person asked for two views and a report at 6.47 s. At 8.50 s Bloop moved its eyes. No camera work began. At 21.51 s the person asked for nine times seven. Bloop moved its eyes again.

Here is the intended counterfactual. These times after the first eye command are illustrative.

1. At commit, retain the words with their existing heard_at key. The normal answer starts immediately. There is no Jev round trip on the way to speaking.
2. At reply end the eyes have moved, no inspection was delegated, nothing was said and no useful result is coming. Schedule a check. Send the actual request, the eye command and its effect, and the live facts that the eyes do not carry the camera and the body can inspect. Don't tell the judge what the expected action was.
3. If Jev finds a definite outstanding physical request with no matching work, the brain starts a physical planning turn using the original words. It goes through the existing task path. The failed conversational decision is not asked to vote again. If a task started in the meantime, discard this recovery.
4. The next question has its own key. The inspection cannot satisfy it. A later photo is evidence for the inspection. It cannot reset the question's clock. If the answer was dropped, reopen only that question.
5. Count the first rescue only if both views and the requested findings reach the person. Count the second only if the person hears 63. A monitor call or a successfully dispatched task earns nothing.

A different person might ask “Can you look annoyed?” and get exactly the same eye command. The tool trace alone does not settle whether anything is missing. This is why the judgment matters.

## Keep the implementation small

Use one new module, src/brain/monitor.py. One session-owned Monitor may hold outstanding observations, an in-flight check per subject and the decisions awaiting a safe place to apply them. Keep the snapshot builder and decision mapping readable as plain functions. No second event log, general policy engine, alert hierarchy, or model-specific departments.

The existing brain continues to own work and evidence. Conversation owns what is said. The monitor owns only the question “is there still something to do here?” and any pending correction. Existing model roles are an implementation convenience. The monitor selects an operation, never a model name.

| Existing location | Minimal change for the experiment |
|---|---|
| scripts/voice_rehearsal.py and scripts/voice_rehearsal_engine.py | Add monitor as plain with a separate observer. Pass no judge to Brain.advice. Give only the monitor an async client using brain.attention.judge. Close it after cancelling its outstanding checks. Trace the actual variant, monitor status and whether synchronous advice ran. |
| src/voice3/conversation.py, hear and reply_ended | Capture final words before Brain.answered discards them, and the reply's calls and line references once known. Include quiet turns and acknowledgments that don't start a normal reply. A dropped or failed reply isn't proof of delivery. |
| src/brain/mind.py, update, act, complete and deliver | Connect task changes, tool outcomes and final findings to their source. Observe the existing delivery path, including interrupted results that are already requeued. |
| src/voice3/conversation.py, finish and look_again | Observe search results and consume a selected speaking recovery at an ordinary opening. Preserve current user priority and a single speaking path. |
| Brain.run and Brain.pursue | Inspect due times on the existing tick. Start asynchronous checks without awaiting them. Consume an already authorized worker correction at the next decision boundary. |
| Brain.suspend, stop and detach | Retire pending corrections and disarm checks immediately. Preserve existing stop behaviour. No automatic resumption across goodbye. |

## What survives an exchange

Use the existing heard_at of each committed utterance as its identity and Intention.number for a job. Keep the source text and quiet flag, links to relevant calls, task numbers and reply lines, time of the last check and what recovery was tried. Retain original text for an outstanding item even if conversation history folds. Keep references to existing evidence rather than copying photographs or duplicating a transcript.

* Every committed human utterance is initially a candidate, even when the speaker chose silence. It is not automatically a command. Keep short adjacent transcript segments together as context. When one reply covers several commits, preserve their IDs and actual words. If several goals share a single utterance, assess the missing part against the whole request. Never resubmit the entire compound command to repeat completed actions.
* Link work at task creation and revision, before a wheel halt can replace the task's timestamp. An amendment changes the same job. The original request, accepted amendments and findings stay together. A second question can coexist with that job. Don't infer a link from tasks[0] or the latest transcript alone.
* A task that is now represented in Brain.tasks needs only one active work check. Preserve any separate answer due from that turn. Once work ends, transfer attention to the promised report until it is heard, deferred by request or no longer wanted. A completed tool, a synthesized sentence and a delivered answer are three different facts.
* Resolve routine turns from their linked outcomes. Audit questionable mismatches at reply or playback end, including an apparent refusal, a reply containing only actions, and an answer interrupted mid-thought. A clean sounding sentence is not enough to dismiss a possible missing job. For the first prototype check the outcome of every completed exchange once in the background, including apparent successes. Measure the cost before narrowing coverage. Suppress duplicate checks for the same unchanged outcome.
* Retire satisfied items and clear background talk, withdrawn work and intentional silence. Park uncertain items until relevant evidence or one follow-up deadline. Do not let old asides generate reminders for the rest of a long session. Keep open jobs and outstanding results through history folding. Discard resolved turn references so this stays proportional to unfinished business.

## When to think

The normal reply, tool dispatch, worker and mouth never wait on Jev. At each relevant event mark the affected subject for review. Brain.run already wakes about every 200 ms. Use that tick to launch due work and check for silence, never for unconditional provider polling.

| Trigger | What to check |
|---|---|
| Reply finishes with no lines, or action fails, is refused or repeats | Is the obligation covered by another activity? Is there useful evidence or a genuine gap? |
| Speech ends or is cut, or an outstanding result remains after a turn | What actually sounded? Was the essential part heard? Is delivery already underway? |
| Worker has a setback or proposes completion | Compare the objective, latest instructions and evidence. A failure can concern the person even while the worker is still trying. |
| Four seconds since an unexplained gap, then eight seconds if still open | Reconsider in context. A person asking for quiet, progress on a long trip and a lost answer require different responses. These are initial scheduling values, never automatic talking deadlines. |

Keep two times distinct. The age of an unmet request never resets on model chatter. The latest relevant evidence may justify waiting longer. Record elapsed time since the last new outcome, including any actual arrival, result, or heard words. Do not assume a repeated attempt or a new model turn counts as progress. When the judge says a long operation is proceeding normally, sleep until a material change or a later check appropriate to that operation. For development try a 30 s recheck for an unchanged active operation. No polling of settled requests.

Allow unrelated subjects to be evaluated concurrently. Coalesce changes while one check for a subject is running. At return, and again before applying a queued correction, compare the specific request, amendments, results, heard words and current activity to the snapshot. Discard superseded decisions. Recheck only if a relevant question remains. Unrelated banter must not continually invalidate a blocked-trip judgment. While the person is speaking, defer intervention until their new words are known.

## What Jev sees

Build one small snapshot per subject. Give Jev the following information once and ask several independent questions in parallel. Example after a failed trip, using only facts available then:

```json
{
  "request": "Go to the kitchen and tell me what's in there.",
  "later_instructions": [],
  "heard_by_person": ["I'll head to the kitchen and take a look."],
  "job": {"destination": "kitchen", "state": "working"},
  "recent_attempts": [
    {"action": "navigate_to", "accepted": true, "goal_state": "failed", "reason": "blocked"}
  ],
  "camera_evidence": [],
  "pending_results": [],
  "person_speaking": false,
  "robot_speaking": false,
  "worker": "planning",
  "seconds_since_request": 8.8,
  "seconds_since_outcome": 0
}
```

Include recent relevant human context, whether a lookup or tool is still running and what is scheduled for playback. Keep queued text distinct from Line.sounded(). Use current task evidence, available navigation status and actual picture captions. A picture ID proves a capture, not its contents. Never send room annotations such as the true object, desired answer, future suffix of an interrupted sentence or outcome of a later retry. Keep original goal and revisions plus a few recent attempts and the last distinct success. Mark unavailable evidence unknown.

### Initial judgment questions

These are starting formulations for development, not frozen prompts. Each question must be answerable from the snapshot without seeing the others' answers.

| Question | Choices |
|---|---|
| What does this person still expect from Bloop in this exchange? Consider later changes, who was addressed and what actually sounded. | Physical work, answer or finding, both, satisfied, withdrawn or background, unclear |
| How does the current activity advance that request? Count new evidence, not effort. | Useful progress, justified wait, no matching activity, repeating without progress, blocked, unclear |
| What communication, if any, would be useful at the next opening? | Deliver available fact, explain obstacle, clarify intent, give requested progress, leave quiet, unclear |
| What should happen to the work itself? Consider prior attempts and any work already done. | Leave alone, take up an unclaimed job, reconsider the approach, unclear |

Compare this decomposition on **development prefixes only** with one holistic decision about the next intervention, allowing “continue” and “uncertain”. In particular test whether the holistic version loses simultaneous needs such as “keep trying and explain the obstacle”. Evaluate a compact snapshot versus including a few more recent turns. Tune on downstream intervention quality, missed opportunities and needless interruptions. Save prompt versions, disagreements and latency. Keep provider scores for diagnosis. Don't assume they are calibrated or multiply them together.

## Decisions have consequences

Apply work and speech decisions separately. Something can merit an explanation and still be worth pursuing. Direct stop, cancellation, pause, explicit quiet, an already satisfied request and a superseding edit take precedence in the affected scope. Never use a new judgment to undo an explicit instruction. Conflicting or unclear answers cannot authorize new physical work. Judge failure or timeout leaves the split running normally.

| Evidence and judgment | Brain operation |
|---|---|
| A clear, single, unclaimed physical instruction, no equivalent task, no useful activity, and take-up selected | Start one ordinary task with the exact request and original timing. Use the existing planning and tool path. Never infer new driving from a question, an aside or an ambiguous fragment. For an unclear or compound goal, reopen the turn for clarification or planning with completed evidence instead. |
| A direct question fell through and no result or reply is in progress | Schedule one answer turn for those exact words. Preserve the original turn identity for evidence, and don't impersonate new human input. |
| A relevant fact is available or partly heard, delivery selected | Promote its existing result to the next suitable conversational opening. Reuse the result, integrate the audible prefix, and request only the missing information. No second lookup. |
| Obstacle or material setback and explanation selected | Wake conversation with the actual outcome and what remains possible. This can happen during planning. If resolved before speech, update or withdraw the explanation. |
| Reconsider selected and progress is blocked or repetitive | At the next worker boundary discard a still-redundant proposed step and ask for one changed plan using the failed evidence. Do not interrupt an in-flight move. If the worker has already changed approach, drop the correction. |
| Useful work, a justified wait, satisfied request, aside, or no clear reason to act | Leave execution alone. An explicit request for quiet suppresses volunteered speech without erasing ongoing work. |

**Speech integration.** Reuse the existing news and conversation mechanism. After a newer direct question but before ordinary pending reports, take one selected recovery. Conversation.ask currently bundles all news. Select only the chosen result for that turn and leave the rest queued. If Brain.deliver already requeued it, move that entry instead of appending another. For a missing answer without a result, use a one-turn developer instruction containing the original request and verified facts. It initiates a real turn, never a hint on an unrelated call. Don't set answering or replace unseen_at just to force a recovery. Those paths can cut speech. Never bypass a user hold or cancel the person's latest answer. Initially wait for a normal mouth opening. If all useful opportunities occur mid-monologue, measure that limitation before changing playback policy.

**Work integration.** Check a pending reconsideration after the worker's free wait and before dispatch of a tool batch. Consume it once. Preserve evidence and normal time and step limits. Pending alone does not authorize stalling an ordinary action while a verdict is in flight. Record a missed boundary honestly. If the next attempt fails identically, explain the limitation once when warranted. Don't invent another destination. Do not add automatic low-level retries.

**Bounded recovery.** Allow one corrective work attempt and one delivery intervention per distinct unresolved issue. A repeated failure, an empty answer, the monitor's own activity or elapsed time alone does not replenish either. Fresh instructions, new substantive findings or a different obstacle can. Verify what actually happened after an intervention. If it failed, keep the unresolved outcome in the trace. Never start a recursive series of “try again” calls.

## How to build and reject it

1. **Trace first.** Reconstruct development prefixes from the old worktree listed in the execution plan. Unit-test source attribution across an amendment, overlapping questions and conversation folding. Compare two prompt formulations and require timely opportunities on distinct failures before attaching authority. No sealed scripts.
2. **Observe in the room.** Use monitor with actions disabled for development only. Log subject, trigger, relevant evidence, prompt version, choices, probabilities, input and output usage when available, start and finish time, and whether the decision would still apply. A disabled monitor and a hung judge must leave the scripted baseline runnable. Keep credentials out of logs.
3. **Enable speech recovery first.** Test a dropped answer, blocked trip, intentional quiet, result already queued and partially heard completion. Confirm exactly one speaker. Then add taking up missing work and reconsideration. Exercise cancellation while the check is outstanding, during delivery and before dispatch. Inspect unsolicited movement as a serious regression.
4. **Exercise duration before freeze.** Run a scripted 10-minute session with multiple open concerns, a long healthy operation, an amendment, interrupted speech and a history fold. Check there are no alerts for old resolved turns, unrelated chatter cannot starve an older obligation, and judgment calls and snapshot size do not climb merely because the session is older. Record live open-item counts and the oldest unresolved age.
5. **Freeze and hand off.** Diff against 809dfdf. No changes to the plain strategy, worker prompt or room timings to improve the treatment. Run the four suites in execution-monitor-plan.md. A result showing useful recoveries establishes the value of the combined mechanism. It cannot prove a simpler implementation could never do the same.

If the implementation starts acquiring a rule for each known failure, stop and inspect the state representation. The questions should generalize. The only hard-coded distinctions should concern facts, authority, timing and which recovery operation is available.
