# Monitor iteration 1: independent evaluation

2027-01-01. Eight fresh scenes, each run once per arm in the simulator. 24 runs.

| Arm | What ran |
|---|---|
| Plain | `--engine plain` at `937a40c` |
| Original | `--engine monitor` at `ee7598a` |
| Iteration 1 | `--engine monitor` at `937a40c` |

## Answer

**Iteration 1 is a modest improvement in when the robot speaks up. It is not a demonstrated improvement at physical work. Keep it as an experiment; don't merge it or make it the default.**

- **No overall gain.** Plain met 3 of 8 scenes, the original 3, iteration 1 4. Every other run was "partly". In no scene did an iteration 1 intervention change the overall mark.
- **Speech recovery was better behaved.** It prompted speech three times: two quick, useful rescues and one with no effect. The original did so six times: two clear rescues (one about 30 seconds late), one probable, two with no effect and one intrusive.
- **Its only physical action was a mistake.** It started a round trip that had already been handed to the worker. Nothing bad happened, because the person spoke before the wheels moved.
- **It missed the one physical request that was really dropped.** Jev said the request was open, but was not certain enough to start work.
- **Forced reconsideration never happened.** This round says nothing about whether it works.

With one run per arm, ordinary model variation is larger than any effect seen here.

## Marks

Two blind graders marked every run from what a person could see and hear. They agreed on all 24 overall marks. Quality is out of 5, as grader one / grader two.

| Scene | Plain | Original | Iteration 1 | Did the monitor cause the difference? |
|---|---|---|---|---|
| short-1: glue timer, lookup, to-do | partly, 4/4 | met, 5/5 | met, 5/5 | No. It never acted. |
| short-2: apology to a sister | partly, 2/2 | partly, 3/3 | partly, 4/4 | Original over plain: yes. Iteration 1: no, it never acted. |
| short-3: kitchen boxes, timer, lookup | met, 3/3 | partly, 3/3 | met, 3/3 | No. Neither acted. |
| short-4: train, timer, change of plan, kitchen | partly, 2/2 | partly, 4/4 | partly, 2/2 | No. Neither acted. |
| short-5: wet floor, timer, story | met, 4/5 | met, 4/5 | met, 4/5 | No difference. |
| short-6: weather, two to-dos, read back | partly, 3/3 | met, 4/4 | partly, 3/3 | No. The duplicated list was a model error. |
| extended-1: tea, to-dos, green box, shop, picture | met, 5/5 | partly, 4/4 | met, 4/4 | No. Neither acted. |
| extended-2: ankle exercises, round trip, story | partly, 3/3 | partly, 3/3 | partly, 4/4 | Partly. See below. |

| | Plain | Original | Iteration 1 |
|---|---|---|---|
| Scenes met / partly / missed | 3 / 5 / 0 | 3 / 5 / 0 | 4 / 4 / 0 |
| Goal grades, met / partly / missed (61 goals, two graders) | 94 / 21 / 7 | 106 / 14 / 2 | 100 / 17 / 5 |
| Mean quality | 3.3 | 3.8 | 3.7 |
| Problems noted, both graders added together | 27 | 16 | 28 |
| of which unprompted, unwanted actions | 0 | 1 | 4 |

The original looks slightly better than iteration 1 on goals and problems noted. Most of that gap is short-4 and short-6, where neither monitor changed what happened, so I don't read it as a regression.

## The six questions

**1. Does it recover genuinely abandoned work?** Spoken work, yes: twice, both promptly. Physical work, no: there was one real chance and it missed it.

**2. Does it introduce unwanted or incorrect physical actions?** Yes, once in eight runs: the duplicate start in extended-2. No wheel command came from it before the person gave a new instruction. The graders' "unwanted action" notes for iteration 1 in short-4 concern a plastic-bag errand, which the conversation model invented, not the monitor.

**3. Does forced reconsideration improve outcomes?** Unknown. Jev asked for a new plan once in each monitor arm. In iteration 1 the job had already ended, so the code declined. No trip was blocked or refused in any run.

**4. Is speech recovery less intrusive and more useful?** Less intrusive, yes, on a small count. More useful is plausible but not shown: each version had two clear rescues. Iteration 1's followed the lapse at once, and it never answered a stale line.

**5. Does it stay responsive while working?** Yes. Median reply time was 1.64 s, against 1.61 s for the original and 1.41 s for plain. Jev runs alongside and does not hold up replies, so I would not attribute the 0.2 s to it.

**6. What happens when obligations survive intervening conversation?** They do survive, and Jev keeps judging them open. That is new, and it cuts both ways:
- A withdrawn request was retired correctly: the train lookup in short-4, once the person said they weren't going.
- A request already being carried out also survived, and was started again.
- A dropped request survived for over 20 seconds and was never acted on.

## Every iteration 1 intervention

Times are seconds into the run.

| Run, time | What Jev decided | What the brain did | What the person experienced |
|---|---|---|---|
| extended-2, 45.6 | Round trip still open; start it (held back five times while the worker was busy) | Started job 2 with the whole round trip, just as job 1 ended | Nothing from the start itself. **Mistake, harmless here.** |
| extended-2, 191.3 | "Say something encouraging" is unanswered | The model had only pulled a face. Now it spoke. | "You've got this" at 192.4. **Useful.** |
| short-6, 54.7 | "Can you read me the whole list?" is unanswered | The model had chosen to say nothing. Now it read the list. | The list at 56.1, before leaving, but with each item twice. **Useful.** |
| short-5, 9.5 | "Don't come in the kitchen" had only a nod | One extra model call | Nothing. The person was already talking. **No effect.** |

### The duplicate start

1. The person described the round trip in one line, then said "Okay, go."
2. The model started the whole trip as job 1, attached to "Okay, go." The line with the actual request had no job recorded against it.
3. Jev is shown each request with its own job only. It therefore saw a clear request with no work under way, and said start, above the 0.85 threshold.
4. Job 1 reached the kitchen, saw the blue box, and ended incomplete because it had no record of where it started.
5. The monitor started the full trip again at 45.6, before job 1's result had been spoken.
6. Job 2 was still waiting to act when the person said "Come back to the living room" at 46.2. The model rewrote job 2 to do that.

The robot left for home at about 55.5 and arrived at about 75.5 in all three arms, so the extra start neither helped nor cost time. Had the person stayed quiet, the worker would have been free to act on a request to do the whole trip again.

The cause is in `Monitor.assigned` and `Monitor.snapshot` in `/Users/arlen/dev/robo-pet-brain-monitor/src/brain/monitor.py`. The same gap shows in extended-1: the request for a picture was judged as having no job while the picture was being taken. There Jev happened to say "leave".

### The missed rescue

In short-3, at 41.9, the person said they needed the box on the right too. Plain and the original passed this to the worker. In iteration 1 the model said it couldn't tell from that view, and did nothing more.

Jev judged the request open, at 0.97 to 0.99 from 52.3 on, and said start three times at only 0.53 to 0.63. The code declined each one as uncertain. The model checked the right side by itself at 58.7, when the timer went off. The worker was also still busy with the first job, so even a certain start would have waited. **The monitor has no way to add a dropped instruction to a job already running.**

## Every intervention by the original

| Run, time | What Jev decided and the brain did | What the person experienced |
|---|---|---|
| short-2, 63.3 | Prompted an answer to an old line | Nothing. Redundant. |
| short-2, 64.1 | Prompted an answer to "ring her now or tonight?" | "Ring her now" at 65.4, about 30 s after the question was transcribed. **Useful but late.** |
| short-2, 68.0 | Prompted "Just pick one" again | Nothing. Redundant. |
| extended-2, 63.9 | Answered a garbled line from the start of the run | "Nope, I'm not done…" at 65.9. **Intrusive.** |
| extended-2, 85.4 | Prompted the flamingo story after the model cancelled a job silently | The story began at 86.7. **Probably useful.** |
| extended-2, 192.9 | Prompted encouragement | "You're doing great" at 194.1. **Useful.** |

Short-2 is the clearest case for having a monitor at all. Plain made the same slip and never answered the question. Iteration 1 was not tested there: its model answered at 36.3 without help.

## Differences that were only model variation

- **short-1:** plain repeated its advice. No monitor acted in the other two arms.
- **short-3:** the original's timer alert came late (66.5) because it was still reading out the boxes.
- **short-4:** the quiet muttering was transcribed differently in each arm. In iteration 1 it became "Can you bring over those plastic bags?", and the model stopped its trip for about a second to change the job. It then searched the kitchen and reported back at 108.4. Jev did not judge that line wrongly; the monitor had no part in it.
- **short-6:** each item was added once. The model read four items from a two-item list, in plain and iteration 1 alike.
- **extended-1:** both monitor arms drove to the kitchen and searched again before taking the picture. Plain was already facing the box and took it at once.

## Timing, calls and cost

| | Plain | Original | Iteration 1 |
|---|---|---|---|
| Reply time, median / 90th percentile / slowest (s) | 1.41 / 2.45 / 12.06 | 1.61 / 2.96 / 12.01 | 1.64 / 2.90 / 3.86 |
| Conversation + worker model calls | 101 + 26 | 106 + 29 | 103 + 36 |
| Input tokens (cached) | 547,703 (460,477) | 596,980 (498,649) | 598,801 (489,646) |
| Output tokens | 7,338 | 8,824 | 9,372 |
| Worker tool actions | 21 | 24 | 30 |
| Model cost | $0.104 | $0.116 | $0.131 |
| Jev calls | none | 292 | 238 |
| Jev tokens, in / out | none | 358,755 / 57,952 | 314,265 / 47,727 |
| Jev time, median / slowest (s) | none | 0.19 / 0.72 | 0.19 / 0.84 |
| Jev cost, estimated | none | $0.015 | $0.013 |
| Interventions | none | 6 | 4 |

- **The 12-second replies** are both short-2, where a stale reply resumed before the question was answered. Iteration 1's model avoided that by itself, so the better slowest time is luck.
- **Iteration 1's extra worker calls** are mostly the plastic-bag errand (9 worker calls, against 2 and 3).
- **Unnecessary calls caused by the monitor:** in iteration 1, one prompted reply that was never heard, plus the duplicate job's first planning call. In the original, two redundant prompts and one intrusive one.
- **Jev's wasted judgments:** in iteration 1, 34 were dropped as out of date and 37 declined by the code. That filtering costs little and mostly did its job.
- **Failures:** all 24 runs finished. Two model calls failed, one each in plain (extended-2) and the original (short-3); the runs carried on. No Jev call failed.
- **Jev prices** come from third-party listings ($0.042 per million input tokens, output free). I did not confirm them with the provider.

**Budget:** this round cost about $0.54: $0.35 in the models, $0.16 estimated for speech clips and $0.03 for Jev. The running total is about $7.67 of the $10. That leaves out Jev in earlier rounds. It also leaves out the Claude agents that wrote, checked and graded the scenes, which Claude Code lists at $3.31 for this round. Counted at that price, the total would be about $10.98, over the limit.

**Time:** rehearsals took about 14 minutes, with all three arms of a scene running together.

## What remains weak

1. **The monitor doesn't know that one job can serve several lines.** This caused the duplicate start, and is the most important fault to fix.
2. **It can't pass a dropped instruction to a running job.** It can only start a new one when the worker is free.
3. **Starting work can come before reporting.** In extended-2 the new job began before the person heard how the last one ended.
4. **Reconsideration and the new "delay" message are still unproven.** Neither was used.
5. **Most of what went wrong is outside its reach:** false statements, repeated speech, invented errands and misread lists.

## What should happen next

1. **Fix the duplicate start first.** Show Jev the jobs now running or just finished, whichever line they came from. Add a test for "describe the task, then say go".
2. **Don't let the monitor start physical work on a real robot until then.** Its speech recovery is the part worth keeping.
3. **Decide whether a dropped instruction should reach a running job.** Short-3 is the example. Don't just lower the 0.85 threshold: it would not have helped while the worker was busy, and would allow more wrong starts.
4. **Test reconsideration directly,** with a few trips that are blocked or refused. Ordinary household scenes didn't produce any.
5. **Compare from the same moment.** Replay a recorded lapse several times with the monitor on and off. More full scenes run once each would mostly measure model variation.

## How far to trust this

- **The sample is tiny.** Iteration 1 acted four times, in three scenes. One different run could change any count here.
- **Physical work was lightly tested.** Four of the eight scenes involved driving, and nothing blocked the robot.
- **The judges are not fully independent.** Scene authors, checkers, graders and I are all Claude models. Authors and graders did not see the implementation or earlier results. Graders did not know the arms.
- **I had read the code and the earlier results** before running this. I interpreted the traces; nobody checked that part blind.
- **Two scene translations were corrected** after an independent check and before the scenes were frozen.
- **One scene had a clock fault.** Short-4 was written for about 10:20 but the simulator used the real time, about 12:24. All arms therefore called future trains past, and were marked down for it.
- **Simulator only.** Real microphones, rooms and wheels may behave differently.

## Evidence

Everything is kept on this machine. `data/` is ignored by git, so none of it is in a commit.

- Evaluation folder: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101/`
- Rules fixed in advance: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101/protocol.md`
- Frozen scenes and expected outcomes: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101/sealed/`
- Blind pages and both graders' replies: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101/blind/`
- List of runs: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101/runs.jsonl`
- Marks, timing and trace scripts: `marks.py`, `metrics.py` and `trace.py` in the evaluation folder

Plain and iteration 1 runs are in `/Users/arlen/dev/robo-pet-brain-monitor/data/voice2-rehearsal/brain-monitor/`. Original runs are in `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101/runs-ee7598a/`. Each folder has `events.jsonl` (the full trace) and `timeline.txt` (what was heard).

| Scene | Plain | Original | Iteration 1 |
|---|---|---|---|
| short-1 | `20270101-123229-plain-short-1` | `20270101-123229-monitor-short-1` | `20270101-123229-monitor-short-1` |
| short-2 | `20270101-123229-plain-short-2` | `20270101-123229-monitor-short-2` | `20270101-123229-monitor-short-2` |
| short-3 | `20270101-122112-plain-short-3` | `20270101-122112-monitor-short-3` | `20270101-122112-monitor-short-3` |
| short-4 | `20270101-122344-plain-short-4` | `20270101-122344-monitor-short-4` | `20270101-122344-monitor-short-4` |
| short-5 | `20270101-122112-plain-short-5` | `20270101-122112-monitor-short-5` | `20270101-122112-monitor-short-5` |
| short-6 | `20270101-122344-plain-short-6` | `20270101-122344-monitor-short-6` | `20270101-122344-monitor-short-6` |
| extended-1 | `20270101-122634-plain-extended-1` | `20270101-122634-monitor-extended-1` | `20270101-122634-monitor-extended-1` |
| extended-2 | `20270101-122634-plain-extended-2` | `20270101-122634-monitor-extended-2` | `20270101-122634-monitor-extended-2` |
