# Monitor iteration 2: evaluation

2027-01-01. Iteration 1 is `937a40c`, iteration 2 is `708cdec`. Simulator only. No code was changed.

## Recommendation

**Iteration 2 is better at knowing which job a request belongs to. It is not a demonstrated improvement overall, and it is not ready to be the development foundation.** Keep it on the experimental branch.

- **The main idea works.** Jev linked a trip's description to the job that "Okay, go" had started, every time. It also added a missed instruction to a running job, which iteration 1 could not do.
- **It brought three regressions.** Jev is now less willing to start a request that really was dropped. It is too willing to start one from a fragment. In one fresh run it prompted a false statement.
- **Fresh scenes show no overall gain.** Plain met 1 of 6, iteration 1 met 1, iteration 2 met none. Almost all of those differences came from the conversation and worker models, not from Jev.
- **Reconsideration changed nothing useful** in the four runs where it reached the worker.

The split between a talker, a worker and an asynchronous judge is still worth pursuing: it runs alongside replies rather than holding them up, and in iteration 2 it made two useful rescues in six fresh scenes. I would fix the regressions below and repeat the focused cases before building on it.

## Your questions

| Question | Answer |
|---|---|
| Does Jev understand which commitments are being served? | Mostly yes. This is the clear gain. |
| Does it recover abandoned instructions? | Sometimes. It can amend an open job. It can't act on a finished one, and it got worse at plain dropped requests. |
| Does it link unrelated requests? | No harmful link was seen. Three links attached small talk or a fragment (such as "Last one.") to the right errand. An unclear phone aside scored .57 and was declined. |
| Does it start unnecessary physical activity? | It can. It started trips just before permission was given, and once from a fragment. No fresh scene had an unwanted start. |
| Does it improve completion and conversation? | Not shown. |
| Does reconsideration help? | No evidence that it does. |
| What does the richer context cost? | About 50–77% more Jev input per judgment. Judgments are no slower. |
| What is outside its reach? | Finished jobs, duplicate jobs, timers that fire silently, false statements, and poor work by the worker. |

## Phase 1: does it work as built?

Yes. The 44 brain, monitor and rehearsal tests and the 270 voice3 tests pass (4 and 75 skipped). Thirteen hand-made situations were put to real Jev three times per iteration. All 78 calls returned valid answers from the choices offered.

| Situation | Iteration 1 | Iteration 2 |
|---|---|---|
| Trip described, then "go", job running | starts a duplicate, 3/3 | links it, .99, 3/3 |
| "And the one on the right?" while the job runs | leaves it | amends the job, .91–.94, 3/3 |
| Separate errand | starts it | starts it as separate, .85–.89 (the bar is .85) |
| Unrelated chat, "just stay where you are" | leaves it | leaves it |
| **Dropped request: "Look to your left and tell me what you see"** | starts it, .93–.97, 3/3 | **wants to, .53–.62, so never acts** |
| **Fragment "So you-", then the trip described** | leaves it | **starts a job, .91–.92, 3/3** |
| Right box asked about after the job finished | leaves it | links at .60–.68, declined |

Swapping the questions and the context between iterations shows that the dropped-request loss comes from the **new wording of the work question**, not from the richer context. Iteration 2's context with iteration 1's questions scores .96–.97.

## Phase 2: the previous failures

Three repeats per arm, or four for the plain trip case. All 32 runs finished. One had a simulator fault, described under Limits.

**Trip described, then "Okay, go" (extended-2).** The association is fixed: iteration 2 linked the description in 4 of 4 runs, at .98–.99. Neither iteration duplicated the trip in the natural runs, so that failure did not recur unaided.

I then forced the talker to stay silent after the description.

- Both monitors started the trip about a second before "Okay, go", without permission.
- The talker then opened a second job for the same trip in 3 of 3 iteration 1 runs and 1 of 3 iteration 2 runs.
- In iteration 2's case the robot came home and **drove off to the kitchen again** at 67.8 s. Jev has no way to merge or cancel a duplicate (`20270101-133616-monitor-trip-silent-r1`).

**Adding the box on the right (short-3).**

| | Iteration 1 | Iteration 2 |
|---|---|---|
| Natural runs that reported the right box | 1/3 | 3/3, all through the talker, not Jev |
| First reply forced to "I can't tell from here" | 2/3, both through the talker | 2/3, both through Jev's amendment |

The amendment is a real recovery: at .96 and .90, Jev added the instruction and the worker then looked right. In the third run the job finished 0.4 s before Jev's judgment. Jev could no longer amend it, scored a new start at .54, and the box was never found (`20270101-132014-monitor-right-box-dropped-r2`).

**Blocked navigation.** All six runs ended honestly as incomplete, with an explanation. The reconsider request reached the worker in four (three iteration 1, one iteration 2). I compared the plan it discarded with the one it made instead:

- Two were identical.
- Two added one distance check, then tried the same route again.

The code is the same in both iterations; only Jev's context differs.

## Phase 3: six fresh scenes

One run per arm. Two blind graders agreed on all 18 overall marks. Quality is out of 5.

| Scene | Plain | Iteration 1 | Iteration 2 | Did Jev cause the difference? |
|---|---|---|---|---|
| short-1: baking help | met, 5/4 | met, 5/4 | partly, 4/3 | No. The worker's report led to a needless remark. |
| short-2: timer, picture, rhyme | partly, 2/2 | partly, 2/2 | partly, 3/3 | No. |
| short-3: nap and story | partly, 2/2 | **missed**, 1/1 | partly, 4/3 | Partly. Jev started iteration 2's story promptly. |
| short-4: treasure hunt | partly, 3/3 | partly, 3/3 | partly, 4/4 | No. |
| long-1: tea, parcel, card | partly, 3/4 | partly, 3/4 | partly, 2/3 | **Yes, for the worse in iteration 2.** |
| long-2: stretches and stories | partly, 2/3 | partly, 4/4 | partly, 3/3 | **Yes, for the better in both.** |

| | Plain | Iteration 1 | Iteration 2 |
|---|---|---|---|
| Met / partly / missed | 1 / 5 / 0 | 1 / 4 / 1 | 0 / 6 / 0 |
| Goal grades, met / partly / missed (both graders) | 66 / 16 / 8 | 73 / 14 / 3 | 68 / 20 / 2 |
| Mean quality | 2.9 | 3.0 | 3.3 |
| False statements noted (both graders) | 14 | 5 | 8 |
| Median reply | 1.44 s | 1.63 s | 1.68 s |

Both monitor arms replied about 0.2 s later than plain, as in the previous round. Jev doesn't block replies, so I can't explain the gap.

### Decisions that mattered

**Good, both iterations: the neck stretches (long-2).** The person said "Do some with me. You can do the neck ones." The talker only changed its eyes or its expression. Jev chose `start` (.89 and .98) and the head moved. In the plain arm the robot said it couldn't turn its head and never did.

Iteration 2 then missed the follow-up. "Turn just your head to the left" scored `link_1` at .68 and was declined, when it needed `amend_1`. The worker glanced right while the talker said it had turned left.

**Good, iteration 2: the lighthouse story (short-3).** The talker set the nap timer, made a sleepy face and stopped. Jev chose `answer` at .83 and the story began at once. Plain had the same lapse and stayed silent until the person asked again, at 30 s. Iteration 1 has this ability too, but its talker didn't lapse.

**Bad, iteration 2: the tea timer (long-1).** With a four-minute timer set, Jev chose `answer` at 161 s, at only .57. The talker, told to "give just the missing answer", said "Your tea's been brewing for four minutes." Only about two and a half had passed.

- Jev contradicted itself: in the same judgment it said the request was a legitimate `wait`, at .90.
- Iteration 1 judged the same request `quiet` in all 28 of its judgments.
- I replayed the recorded input five times per variant. As recorded, it is a coin toss (.51–.57). Without `commitments`, which held only the finished box errand, it is `quiet` at .97–.99 every time. Telling Jev the time left on the timer did not help.
- Speech has no confidence bar, so a coin toss was enough to act.

**Near miss, iteration 2: "Hey, Bloop." (short-4).** Jev judged the greeting alone as `start` at .90, because it read the next request into it. It was held back only because the conversation was busy, and the next judgment fell to .84.

**No authority, iteration 1: never came home (short-2).** The worker finished "incomplete" in the kitchen. Jev kept asking for a new plan (up to .83), and each was declined because the job had ended. Iteration 2 has the same limit.

### What kind of failure each one was

| Kind | Examples |
|---|---|
| Incorrect judgment | Starting from a fragment or greeting; linking the head turn instead of amending |
| Context that misleads | A finished errand making a pending timer look answerable |
| Implementation limit | No amending or replanning a finished job; no merging duplicates; no confidence bar on speech |
| Missed opportunity | Dropped requests held just under the bar |
| Model variation | Most phase 3 marks; the right-box result in the natural runs |

### Outside the monitor's reach

- **A timer that fires silently.** In iteration 1's short-3 the talker met the wake-up with a happy face and no sound. The person was never woken. The request had already been closed, so Jev was never asked. Iteration 2 closes requests the same way.
- **False statements and bad reports.** These include "I've turned my head to the left" and a promise to carry a box.
- **Unrelated instructions passed to the worker.** In two focused runs the talker gave a 40-second timer to the kitchen job, and the worker sat waiting for about 19 s.
- **The start of a round trip isn't recorded**, so the worker often stops at the far end. This happened in six of the eight natural trip runs.

## Cost

| Jev, per judgment | Iteration 1 | Iteration 2 |
|---|---|---|
| Input tokens, fresh scenes | 1,358 | 2,401 (+77%) |
| Input tokens, focused cases | 1,417 | 2,128 (+50%) |
| Median / 90th percentile latency, fresh scenes | .15 / .27 s | .16 / .27 s |

Iteration 2 made fewer judgments in the fresh scenes (213 against 251), so its total input there rose 50%.

| Spending this round | USD |
|---|---|
| Robot models, 50 runs | 0.75 |
| New speech clips (estimate) | 0.21 |
| Jev in the runs (estimate) | 0.10 |
| Jev in direct checks (estimate) | under 0.02 |
| **Robot budget used, including the earlier $7.67** | **about 8.75 of 10.00** |
| Evaluation agents, outside that budget | 2.51 |

Jev's price, $0.042 per million tokens, is unconfirmed. Rehearsals took about 23 minutes of wall time.

## Limits

- **Phase 3 is one run per arm.** It can't separate a small real effect from model variation. The traced decisions are stronger evidence than the marks.
- **The focused cases use three or four repeats**, and two of them force a failure. They show what the monitor can do, not how often it is needed.
- **The simulator lacks the goal's x and y**, which iteration 2 reads on every tick. One iteration 2 run crashed (`20270101-131636-monitor-trip-r3`) and is kept. I supplied the values in the evaluation runner for all later runs. The real navigator already provides them.
- **The evaluation runner changed after its hash was frozen**, to add the forced silence for phase 2. Phase 3 doesn't use that option.
- **Eight focused runs overlapped phase 3**, which raised the computer's load. Reply times may be slightly affected.
- **The timer replay was done after grading**, to explain a result. Nothing was tuned.

## To discuss before any change

In the order I would take them:

1. Restore the clarity of iteration 1's `start` wording for dropped requests, and keep link and amend.
2. Stop a fragment or greeting from borrowing the next message's request.
3. Require confidence before speaking, and don't `answer` a request Jev itself calls a `wait`.
4. Show finished jobs to the work question only, or otherwise keep them from affecting speech.
5. Decide what Jev may do with a finished but incomplete job, and with a duplicate.
6. Either give reconsideration new evidence to work with, or remove it.

Recording where a round trip began would probably help the robot more than any of these, and has nothing to do with the monitor.

## Evidence

Everything is under `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101-iteration2/`, which git ignores.

- Direct Jev checks: `verify/`. The timer replay is `verify/ablate_timer.py` and `verify/ablate_timer.txt`.
- Focused runs: `focused/runs.jsonl`. Fresh runs: `runs.jsonl`.
- Scenes and criteria: `sealed/`. Grades: `blind/`. Grades with arms revealed: `opened.txt`. Protocol: `protocol.md`.
- Iteration 1 run folders: `runs-937a40c/`.

Plain and iteration 2 run folders are in `/Users/arlen/dev/robo-pet-brain-monitor/data/voice2-rehearsal/brain-monitor/`.

| Fresh scene | Plain | Iterations 1 and 2 (same name, different folder) |
|---|---|---|
| short-1 | `20270101-132754-plain-short-1` | `20270101-132754-monitor-short-1` |
| short-2 | `20270101-132500-plain-short-2` | `20270101-132500-monitor-short-2` |
| short-3 | `20270101-132817-plain-short-3` | `20270101-132817-monitor-short-3` |
| short-4 | `20270101-132241-plain-short-4` | `20270101-132242-monitor-short-4` |
| long-1 | `20270101-133017-plain-long-1` | `20270101-133017-monitor-long-1` |
| long-2 | `20270101-132242-plain-long-2` | `20270101-132242-monitor-long-2` |
