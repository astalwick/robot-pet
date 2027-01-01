# Persistent brain implementation contract

Worktree /Users/arlen/dev/robo-pet-brain-monitor, branch brain-monitor. Reviewed code at 18dc9ff. Read AGENTS.md. The previous draft at 44fc1dd is superseded. This document specifies changes to the existing split implementation. Keep Voice3 selectable and the service default. No changes to deployment, model selection, navigation, wake word, personality, or dependencies.

**Hand off one numbered packet per assignment. Start with 01 only.** Within that packet write the reproducer first, observe the failure, make the smallest change, run the listed checks, commit locally and stop. Report the failing assertion before, observed behavior after, tests and skips, commit, diffstat and remaining limitations. The next packet starts from that commit. No push, paid calls, robot use or evaluation harness rewrite. If a contract conflicts with an existing behavior, report the specific example and recommendation. Do not silently redefine the test, implement both policies, or compensate downstream.

Numbers below for timing, windows and confidence are starting engineering choices, not measured optima. Keep them local. No new frameworks, background services, generic event system, policy registry or text matching for the examples. Do not reintroduce an extra Luna turn to approve a Jev action. Existing plain, monitor and rehearsal shadow must keep working.

## Why this sequence

On January 1 Bloop found the vacuum, answered a weather question mid-search and followed a redirect. Keep those wins. See data/voice-recordings/2027-01-01-152545.json and .log in this worktree if available. Filter notes to 15:17:46–15:24:23. At 15:19:44 Jev got a blocked trip explained in 1.4 seconds. On a later block the worker polled the same sensor five times and Jev judged “stuck” while the person waited. At 15:22:36 and 15:23:47 side conversations held ready actions for over six seconds. At 15:22:52 the person genuinely redirected the job. Generated sentences and audible speech differed at 15:24.

The unit of work is a job. A person can create several jobs in one turn, change a job across turns and hear a result in a later session. Establish those identities before extending lifetimes. Then give Jev direct control over two decisions that matter to walking and talking. Keep the existing fast exact timer and stop paths.

## 01 — One turn can change more than one job

Scope only src/brain/mind.py, src/brain/monitor.py and tests/test_brain.py, tests/test_execution_monitor.py. No scheduling changes, model calls, schema changes or new files in this packet.

**Reproduce first.** In BrainTest use the existing fake worker. These are calls to Brain.update with an empty say. Pass each utterance through brain.hearing(text, False, t) before dispatch and answered(t) afterwards. Execute same-turn calls before answered. Assert returned numbers, requests, sources, instructions, task count and status, not just ok.

| Setup and calls | Required result |
|---|---|
| t1 start kitchen. t2 cancel #1, start hall | #1 cancelled, #2 pending with goal hall. No kitchen instruction in #2. |
| t1 start kitchen, queue hall after #1 | Two jobs in order. #2 has the hall goal. Replay both calls at t1 and still have exactly two. |
| Complete #1, replay its start at t1 with paraphrased wording | Return #1 even after completion. No worker runs again. |
| Jev starts #1 at t1, Luna starts at t1, then “okay go” starts at t2 | Same-turn return #1. Later start declined with current task. Only explicit queue adds an errand. |
| t1 start A, t2 pause A, t3 start unrelated B | A stays paused, B admitted. A request to resume A while B is running gets an explicit conflict, with no cancellation of B. |

I reproduced the first two failures and the paused-job refusal on 18dc9ff. Cancel/start returns success with number 1 and status cancelled. Start/queue returns success with number 1 and status pending. Both leave only the kitchen job. Paused A rejects B as already assigned. The existing focused suite still passed (119 run, 31 skipped). Add these two tests directly to BrainTest before touching source, then add the remaining rows. No new fixtures required.

~~~python
async def test_cancel_and_replace_in_one_turn(self):
    self.brain.hearing("Go to the kitchen.", False, 1)
    self.brain.update(1, "start", None, "Go to the kitchen.", "")
    self.brain.answered(1)
    self.brain.hearing("Forget the kitchen, inspect the hall.", False, 2)
    self.brain.update(2, "cancel", 1, "", "")
    result = self.brain.update(2, "start", None, "Inspect the hall.", "")
    self.brain.answered(2)
    self.assertEqual(result["number"], 2)
    first, second = self.brain.tasks
    self.assertEqual((first.status, second.status), ("cancelled", "pending"))
    self.assertEqual(second.instructions, ["Inspect the hall."])

async def test_same_turn_queue_and_replay(self):
    self.brain.hearing("Inspect the kitchen, then the hall.", False, 1)
    for _ in range(2):
        first = self.brain.update(1, "start", None, "Inspect the kitchen.", "")
        second = self.brain.update(1, "queue", first["number"], "Inspect the hall.", "")
        self.assertEqual((first["number"], second["number"]), (1, 2))
    self.brain.answered(1)
    self.assertEqual([job.request for job in self.brain.tasks],
                     ["Inspect the kitchen.", "Inspect the hall."])
    self.assertEqual(self.brain.tasks[1].instructions, ["Inspect the hall."])
~~~

Implement in this order.

1. In Intention add immutable admission metadata recorded once at creation. Use a single tuple (source timestamp, action, predecessor number) for start or queue. For start the number is None. Keep heard_at for motion ordering and sources for attaching utterances. Never rewrite the admission tuple during revision, cancellation or halt. A single start per timestamp is deliberate. Additional errands use queue. Multiple distinct followers form a chain. If the same queue slot is requested with a different goal, return a conflict instead of silently returning the wrong job.
2. In update replace the existing timestamp-or-sources scan with exact admission lookup **before** active checks. Keep same-source protection for a Jev rescue spanning transcript fragments by recording which timestamps authorized the original start separately from later amendments. A cancel or report is never an admission. When a start at the same timestamp was itself just cancelled, require a fresh explicit request instead of guessing. Do not use semantic similarity.
3. For same-turn follow-on jobs use the supplied self-contained request as instructions. When queue follows start in that reply, narrow the first job’s compound instruction to its own goal too, before releasing the turn. Verify the first worker never attempts the hall. Keep original wording in sources. For the first standalone job preserve existing exact words and split-transcript behavior. Keep report and amend idempotent. In Monitor.assigned scope cleanup to the old job's item. Cancelling A must leave the new turn available to own B or a question. Check the case where the old and current items differ.
4. Define occupied as working or pending (refine to runnable pending in 02) for start eligibility. Keep paused jobs visible in active() for resume, cancellation and context. Use the same eligibility in Monitor.can_start. Don't change how Brain.run selects pending work yet.
5. Add one integration test using Conversation.start with two task Calls on one Reply. Record that both results contain the correct numbers and a cancellation cannot leave the old worker driving. Keep existing stop ordering tests. Run the focused command below.

**Review gate** Inspect the diff. The only new identity is admission provenance on Intention. There is still one list of tasks, one worker and one admission function. Reject a second deduplication path in Luna or Jev. Report any ambiguity around two tool calls using the same source.

## 02 — Dispatch dependent work and handle planning failures

Scope mind.py, monitor.py and focused brain tests. Build on 01. Use the predecessor in the admission tuple. Extend the existing task action enum with queue_always for an explicitly independent follow-on. Keep queue as the default dependent action. Update ASSIGN and TALK together. No new required argument. For one continuous chore prefer a single goal. For two calls within one reply, allow a queue with null number to reference the one unambiguous start from that same source. Resolve the number before deduplication. Reject missing or ambiguous predecessors. Never guess the latest job globally.

Replace the first-pending selection in Brain.run with a scan in creation order. Skip waiting candidates and continue scanning. Use the same runnable definition for working(), idle and admission. Do not keep a session awake for a blocked queue alone.

| Predecessor | queue | queue_always |
|---|---|---|
| pending, working, paused | wait | wait |
| done | run | run |
| incomplete | mark incomplete, report unmet prerequisite once | run |
| cancelled | cancel downstream | cancel downstream |

Global stop cancels the whole chain. No dispatch until the previous worker has finished cancellation. If a dependent is skipped, propagate the same check to its followers. Preserve order of reports and avoid the current pending.insert(0) reversal. Test A→B→C with A paused, an unrelated D runs, A resumes, fails, B is skipped and C depends on B. Repeat with an independent B and successful A. Inspect tools.run calls and terminal states. Test actual tool schema through Conversation.start.

Replace the elapsed-since-creation test in pursue with accumulated active seconds. Start the clock when dispatched, freeze on exit including cancellation, exclude queue and pause time. Preserve the existing allowance for long trips by excluding time inside navigate_to, without resetting prior accumulated work. Count a parallel batch once. Keep max_steps. Use a patched monotonic clock in tests.

On a planner stream exception discard the whole partially streamed call list. Retry once with identical evidence, without executing any partial tool. A second failure completes incomplete with reason and last successful action. Never retry CancelledError or a tool through this path. Test a stream that yields move then raises, followed by finish. Assert zero moves. Also test an already executed move followed by two failures. Assert one move and one incomplete report. Keep revision during a retry able to cancel it.

## 03 — Separate hearing loss, goodbye and stop

Scope src/voice3/ears.py, conversation.py, mind.py and corresponding tests. First inspect the current ears.listen link lifecycle. A failed opening emits deaf. A dead receiver can go straight into reconnect. Add a link-ready event on successful opening and signal loss on actual disconnect including send failure. Suppress repeated loss notifications for the same outage. Keep legacy stop behavior for voice3.

| Trigger | Immediate behavior | Retained and next action |
|---|---|---|
| Explicit stop | Existing wheels halt and mouth cut synchronously. Cancel worker, deferred starts and pending reports. | No old plan may run. Preserve existing compound “stop, then…” handling. |
| Hearing lost while working | Halt wheels immediately, cancel worker, invalidate in-flight interventions. | Pause running job, retain queue dependencies, evidence and undelivered reports. Once hearing returns say once that work paused and why. Require explicit resume. |
| Goodbye or dashboard end | Halt session-owned motion, pause unfinished work. | Do not restart on next wake. Preserve already earned findings. |
| Idle while nothing is moving | Detach. | Do not halt unrelated dashboard motion. |

Use separate pause and cancel behavior in Brain.suspend. Avoid calling the destructive stop path then trying to reconstruct state. Clear partial speech holds on loss. Invalidate previously computed actions before reconnect. A paused predecessor still blocks its followers. A standalone pending job at disconnect becomes paused too. Discard unfinished speech-specific judgments, preserve job ownership. Tests send actual events through Conversation.take, including loss twice, ready twice, stop during outage, and a cancelled late Jev response. No new movement until resume. Do not change the physical stop detector.

## 04 — One brain across two real sessions

Scope src/robot_voice3.py, src/brain/session.py, mind.py, monitor.py, scripts/voice_rehearsal_engine.py and service/rehearsal tests. Keep Engine per scene. No daemon.

1. Split session.connect into construction and attachment. Construct once inside the service event loop for split modes. Store the brain and its run task outside the list cancelled at session end. Use the service shutdown finally to cancel and await it, then close Jev's one AsyncClient. Surface a failed run task in the owning loop. No Jev client in plain. Keep model and wheels session-local. Attach the current wheels and Terra partial **before** replacing voice.think_job with the talk partial, as connect does today.
2. On attach use Brain.listen and brief. On detach mark the instance unavailable for dispatch before cancelling and awaiting session-bound work. Remove old voice, direction, wheels and model references after cancellation. Brain.run may observe body while detached. No worker, microphone, speech or Jev conversation judgment may run against the old session. Keep standalone test capability for an explicitly constructed headless Brain with a worker. Do not use voice is None as the sole test of service availability.
3. Handle service chat expiry in one place. After ten minutes reset chat and todos in place. Retain pictures referenced by unfinished jobs or undelivered results. Drop expired unrelated images. Before trimming completed jobs replace len(tasks)+1 with a monotonic number and both tasks[number-1] lookups with lookup by number. Retain active jobs, required predecessors, undelivered results and the last three terminal jobs at chat reset. A stale number cannot resolve to another job. No copying the entire previous chat into a new prompt.
4. Keep owed findings on the brain until delivery is acknowledged. On detach collect unfinished result calls from news, asked and delivering once by job number. Keep sounded prefixes only. Drop session-owned playback objects. Never transfer running asyncio tasks into the new Conversation. Reattach paused work as visible state without restarting. Keep pending delivery from being cleared by a second detach.
5. Update rehearsal wiring to call the same construction, attachment and shutdown functions once. Keep the same variant names and test the service path independently.

Test through two service sessions with fake audio, sockets, model and ends. Assert same brain and Jev client, different conversations and mouths, new worker uses second client and wheels, one run loop, no automatic motion, exactly one pending report, one close. Repeat past ten minutes and after pruning #1 while #4 is active. Run the broader tests below. Stop here for lifecycle review before implementing any new model authority.
## 05 — Make existing Jev actions reliable

Scope src/brain/monitor.py, mind.py, tests/test_execution_monitor.py. Preserve the current question wording and thresholds during this packet. No new model calls per normal check.

- Keep check responsible for awaiting decisions and verifying the item is current. Extract a pure choice function taking answers and current facts and returning one action plus reason. Apply it in one place. Keep the existing note names. Shadow logs the proposed action without applying it. In particular an uncertain start must still consider the existing clarify choice. Never convert low confidence into permission to move.
- Remove latest from the blanket equality comparison. Invalidate a job judgment on changed job, evidence, result delivery, cancellation or relevant instructions. An unrelated utterance alone must not reset every job. For an unassigned physical start retain the stricter invalidation on new speech until its relationship is resolved. No delayed start may outrun “never mind”. Keep the existing cancellation and fragment tests. A request may be matched to a described job using prior context. Pass at most eight preceding heard messages, ending at that request, into the first rescued worker turn. Later words cannot turn a fragment into authorization. Resolve references from context, ask if still ambiguous.
- Count a check only after valid required answers and a current snapshot. On missing provider output retry after one second, then four, then leave outstanding work with the normal conversation path until evidence changes. No busy loop. Two successful checks can retire a concluded aside, never an explicitly open unresolved job. Preserve the normal cadence for active work. Test missing, missing, valid with fake time.
- Replace the global hold early return with a speech hold. Continue observing jobs. Have Luna explicitly release the hold using the existing reply/tool path when addressed to resume. Add a resume_speech own tool only in split mode if needed. TV speech, an unrelated question or say_nothing do not release it. Direct questions can still be answered. Do not hold a due cue or an explicit stop. On release revalidate deferred speech against current findings.
- Keep Conversation.look_again priority for task_result and exact timers. Keep monitor promotion for ordinary tool results such as search_web. Test promotion through look_again. Mixed “forget the kitchen, what's the weather?” must cancel the job and retain the lookup and answer. Pass the actual two calls through the reply path.

Test all rows with the existing fake judge including shadow, changed evidence mid-call and a long-running unrelated job. Report any changes to Jev prompts separately from policy changes.

## 06 — Let Jev release a ready step while someone talks

Scope src/brain/monitor.py, mind.py, src/voice3/conversation.py and tests. Reuse attention.judge through Monitor.judge. Do not alter speech playback or suppress Luna's responses. Do not put an await on the transcription path.

Existing path: hear_partial → Brain.hearing → free.clear. Brain.pursue waits on free after planning and act waits again. A committed request's normal monitor check is too late for this. Introduce one independent question named dispatch. Start it immediately when a physical job is working and meaningful partial speech begins, or on commit if there was no partial. On changed partials keep at most one pending newest text per utterance while a judgment is running. Superseded answers have no effect. Commit is the final text. Avoid resubmitting identical input. Stop detection always runs first.

Send words so far, partial/committed, quiet, last eight heard messages, job number, current goal, latest completed action, next action if known and current block. Initial prompt:

> Can the current job take its next step while these words are being spoken? Choose continue for clearly unrelated speech or an independent question. Choose hold for an incomplete possible instruction, a possible reference to this job or ambiguity. Choose change when these words redirect, pause, cancel or change the job. Quietness alone cannot settle this. Judge only dispatch, never whether to answer.

| Outcome | Effect on worker |
|---|---|
| continue at or above 0.85, current text and same job | Release this utterance's hold now. No waiting for Luna. |
| hold, missing, uncertain or failed | Existing hold until normal resolution. No extra wait for Jev once Luna resolved it. |
| change | Hold for the actual instruction. Luna's task update revises or cancels. No motor command from the classifier. |
| later partial changes meaning | Immediately restore the hold and rejudge. Ignore old answer. |
| plain or shadow | Preserve old timing. In shadow record what would have happened. |

Track released utterances separately from heard/attending. Never call answered to release a dispatch hold. That would erase instructions. Have settle compute free from all unresolved holds, including the current partial. Clear partial state on commit, broken-off speech, timeout, stop and detach. Preserve stop before every dispatch. Log hold start, release time, reason and action dispatched or discarded.

Proof with a gated worker and scripted judge: finish planning a look during loud side conversation, keep Luna blocked, return continue, assert one look before reply. Repeat with quiet “actually check the other side” and change. Assert zero obsolete looks and one revised look. Resolve an old continue after the correction and after stop. Repeat with provider failure and shadow. Verify an unrelated question is still answered and the same computed step is reused. No wall-clock sleeps to simulate model quality.

## 07 — Assess a setback independently of the original request

Scope mind.py, monitor.py and tests. Implement one concrete body decision first. No synthetic Monitor.hear, global queue of arbitrary events or extra judge per 200 ms tick.

Keep one current setback on the affected Intention. Record first observed time, block or failure reason, evidence index, last response and whether the person heard it. Open it when observe_body sees a new block affecting current movement, when act returns a failed navigation goal (including ok=true with goal.state=failed), or when a repeated unchanged check demonstrates no progress. A matching body block and failed trip describe one setback. End it on clearance plus renewed progress, revision, cancellation or job completion. A new block after clearance starts fresh, even for the same sensor. Ignore battery jitter and isolated sensor noise while idle. Allow an independent body decision for a low-charge threshold crossing before any utterance. Retain current deterministic low-charge notice as plain/provider-failure fallback. No autonomous movement from an idle observation.

Judge immediately on failed action, after a block persists two seconds, or when a second identical unproductive check completes. Recheck on material change or after four seconds without progress. Never let a pending judgment for the original request produce a second explanation for this same event. Use one speech owner per setback. Preserve regular monitoring of dropped requests. Pass job goal, observed block, elapsed time, attempted actions and results, last progress, recent heard conversation, previous advice and what has actually played. Initial question:

> Given the current obstacle and what has already been tried, what would help now? Continue if useful progress is happening. Wait if a short-lived condition is resolving. Replan if there is a materially different feasible approach. Explain if the person needs to know about a setback. Ask for help if progress requires the person. Do not repeat a heard explanation without a new development.

| Choice | Concrete effect |
|---|---|
| continue | Leave worker alone. |
| wait | Hold only the failed action's repeat until new evidence or the next four-second check. Do not block unrelated speech. |
| replan | Invalidate the unexecuted proposal and present failed action and reason to Terra on its next plan. Require a different approach or report inability. Never cancel an unrelated live movement. |
| explain | Give Luna a grounded recovery with the actual failed step and remaining goal. Worker can continue useful work. |
| ask for help | Pause the affected job, ask for the needed intervention once and retain the resume point. |
| missing or below 0.85 | Leave ordinary execution in charge. Record abstention. |

Bound replan to one per unchanged setback. If Terra proposes the identical failed action without new evidence, withhold that repeat and ask Jev again with the attempted replan shown. If no alternative emerges, report incomplete with reason instead of looping. Do not manufacture a forced win for Jev by giving plain a different worker prompt. In shadow log decisions only. Verify action eligibility at execution time. Cleared block cancels pending speech before it begins.

Test without any Monitor.hear call, then with a five-minute-old job. Simulate block → failed goal → explanation → clearance → progress → same block → help. Assert two distinct episodes, one message each, including a delayed response from the first episode. Test brief self-clear, ignored idle noise, low charge before speech, failed judge, one genuinely different replan and one repeated proposal. Show the actual next tools and audible lines.

## 08 — Deliver milestones and due work

Make two commits. Use mind.py, conversation.py, tools.py, monitor.py and tests. Preserve ALARM above REPORT above ordinary speech.

**08a.** Add worker-only tell with required finding string. Call it alone after the event has happened. Handle it in Brain.act before tools.run. Queue a report and return to planning immediately. Include task number and evidence index as report identity. Use the same delivery path for finish and tell, with kind milestone or final. Keep milestones before the final, never complete a job on tell. Suppress a pending milestone on cancellation or superseding revision. A requested milestone uses REPORT priority. Keep wait(cue) on the direct clock path.

Record the report's lines until playback ends. Only fully sounded lines count as delivered. Store the heard prefix when interrupted and pass it with remaining findings to Luna. A combined answer and report interrupted during unrelated chatter must not replay an already heard fact. Preserve existing say_nothing behavior when nothing remains. Keep final delivery recoverable across sessions using packet 04. Verify arrival → tell → look while Luna is blocked → finish. Interrupt first before any playback, then halfway through location, then after the location was heard. Inspect sounded text and subsequent model input. Test stop and wake between report and playback. No duplicate arrival.

**08b.** Keep set_timer and cancel_timer schemas intact. Add split talk tool schedule_task(seconds, request) only for an explicit delayed action. Use the existing timer list with note=request, rings_at and kind=task. Store the original authorization and self-contained goal. Unmarked timer entries remain spoken cues. Cancel by exact note as today. Inspect the wake check and opening text as well as Conversation.look_again. Only look_again consumes due entries. An explicit global stop cancels scheduled physical actions, preserves ordinary reminders. Goodbye pauses current work but leaves deliberately scheduled future actions due at their specified times. This is a policy choice to confirm before hardware use.

When due, wait for live hearing before dispatch, submit through update exactly once with a distinct source per schedule, and never borrow an unrelated current transcript. On conflict retain as a paused job and offer a choice once. Do not silently launch it after the other job. A timer waking a sleeping robot never resumes old paused work. Test two identical reminders, cancellation, hearing outage, simultaneous speech and expiry, active conflict, and “remind me to check” versus “check”. A timed action has explicit prior authorization. Jev judges resulting setbacks, never delays the deadline.

## 09 — Bound context without losing evidence

Commit speech and visual changes separately. Inspect model inputs before changing prompts.

1. Keep Brain.act evidence and note output. Remove per-step private progress messages from the shared log. Supply current state once via Brain.state. Keep last three useful outcomes, goal, location and block. Avoid duplicating task_result via both deliver's private message and ask's results. Keep it in the current ask and retain one compact history entry after delivery. Verify by counting a unique finding in the actual Luna input. tools.run(update_todos) already clears a fully done list. Test that path and a partially complete list during an aside. Change cleanup only for a reproduced leak.
2. In pursue keep full evidence on the task. Send goal, original position, instructions, latest body, latest six detailed steps, older compact action/outcome summaries and picture IDs with their pose captions. Include at most the three newest distinct pictures automatically. Expose existing show_pictures to WORK_TOOLS for an earlier clue. Handle retrieved IDs explicitly in act. tools.run returns a flattened list for retrieval, so the current views identity lookup cannot find it. Reuse stored IDs, never create a second picture or lose the old one. Show requested views on the next turn, then return to the normal window. In WORK explain the picture window, how to retrieve and when a fresh viewpoint is useful. Do not claim a room is clear from pose metadata.
3. Script 20 views and an early clue. Assert at most three automatic image parts in each normal request, old clue retrieved on demand, no growth of stored pictures on retrieval, original return coordinates preserved. Confirm current location and task findings remain answerable. Record actual input sizes. No extra summarizer call, classifier or persistent image cache.

## Verification and sign-off

Run in this checkout. Focused command after each packet. Broader commands after lifecycle changes and at the end. Run the same commands on the starting revision before attributing failures. No resetting a dirty checkout.

~~~sh
cd /Users/arlen/dev/robo-pet-brain-monitor
source /Users/arlen/dev/robo-pet/.venv/bin/activate
export PYTHONPATH=src:tests
python3 -m unittest tests.test_brain tests.test_execution_monitor tests.test_voice3_conversation tests.test_stop_ordering
python3 -m unittest discover -s tests -p 'test_*voice3*.py'
python3 -m unittest tests.test_brain tests.test_execution_monitor tests.test_voice_rehearsal tests.test_stop_ordering tests.test_nav_node tests.test_robot_head tests.test_redeploy_robot
git diff --check
~~~

For later live verification, hand back the exact commands from the existing harness, full paths, predicted runtime and costs before spending. Compare plain and monitor on the same split build. One short paired pass each for a fresh mid-search aside plus redirect, a cleared and recurring obstruction, and a timed report during interruption. Include loud background speech and a quiet real instruction. Use a supervised two-wake hardware check for pause and resume once authorized. No automatic full-suite run. Compare lost requests, wrong actions, unnecessary waiting, progress, actual heard speech and usage. Tie each claimed Jev effect to the decision and the next action. A single run is illustrative. No Jev-versus-Luna classification contest.

Retiring old Voice3 and changing the default require a separate decision after hardware evidence. They are outside all nine packets.
