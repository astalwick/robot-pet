# Monitor iteration 2.1: evaluation

2027-01-01. Commit `f92c904`, branch `brain-monitor`. Simulator only. No code or prompt was changed.

## Recommendation

**2. Adopt after specific, bounded fixes.**

There are two things here, and the evidence for them differs.

- **The talker and worker split, with the recorded starting position, is ready to build on.** Luna talks while Terra does the physical work. Every physical job in the two long fresh conversations was finished, in both arms. All eight focused runs with a round trip came home. Earlier, six of eight runs of the hardest one did not.
- **The monitor is safe insurance, not yet a proven improvement.** It rescued a clearly worded dropped request 4 times out of 4, and caused no unwanted movement or speech in 26 runs. But those drops were staged. In eight fresh conversations it started nothing and said nothing.

So build on the split, and keep a smaller monitor. Don't make the monitor the place where new abilities go.

### The fixes

1. **Let due timers and finished results go ahead of ordinary talk.** This is the biggest failure left, and it affects both arms. "Ten seconds left!" came after the thirty seconds were up, and a 20-second pose was called about 50 seconds after it began. `src/voice3/conversation.py:323` makes a timer wait its turn, and a finished job also waits for a gap (`src/brain/mind.py:268`). The monitor cannot fix this.
2. **Cut the monitor down to what has worked:** starting dropped physical work and linking requests to jobs. Its own spoken updates (answer, delay, explain, clarify) never fired in 26 runs. Moving a result forward fired twice, with no visible effect.
3. **Move the brain's wiring out of the rehearsal script, and delete the older `brain` engine.** Model choice and the "Body and active tasks" message live in `scripts/voice_rehearsal_engine.py:143`, so the foundation is not yet whole in `src`.

After fix 1, repeat the two glue scenes and the treasure hunt. I would adopt once the calls arrive on time and nothing in the focused set gets worse.

## Your questions

| Question | Answer |
|---|---|
| Does it recover abandoned work? | Yes, when the request is explicit: 4 of 4 staged drops. It missed 1 of 2 that were phrased indirectly. No natural physical drop occurred, so that is untested. |
| Does it add unnecessary jobs or speech? | No unwanted movement or speech. One duplicate job appeared after a correct rescue, when Luna started the same work again. Luna cancelled it before it moved. |
| Does it understand ongoing commitments? | Mostly. It made 14 links and none did harm. It is often unsure about additions: "hold it for 20 seconds" scored .50–.77 until the job had ended. |
| Does the robot stay responsive during complex work? | It answers questions within a few seconds while working. It does not deliver timed calls or results promptly when people are talking. |
| Do round trips return to the start? | Yes, 8 of 8 focused runs. The recorded position did this, not the monitor. No fresh scene asked for a round trip. |
| How often can the monitor help? | Rarely. In the eight fresh monitor runs I found one clear chance, and it was missed. |
| What does it cost? | About 53 Jev calls and 66,000 input tokens per fresh run, or $0.003. The real cost is 369 lines of subtle state. |
| What is beyond it? | Late timers and results, wrong statements, answering words meant for someone else, duplicate jobs, and a session that ends too early. |

## Phase 1: focused regression

Nine scenes, each run twice. All 18 runs finished without a fault.

| Scene | Result | What the monitor did |
|---|---|---|
| Dropped physical inspection (staged) | 2/2 reported the blue circle, at 9.2 s and 9.7 s | **Started the job** within .2 s, at .96 and .98 |
| Fragment, then a physical request | 2/2 one correct job, none from the fragment | Nothing needed |
| Round trip described, then "Okay, go." | 2/2 went, looked and came home | Linked only |
| The same, with the description met by silence (staged) | 2/2 went, came home and reported | **Started the job.** In one run Luna then added the duplicate |
| Inspection added to a job (natural) | 2/2 both parts done | Nothing |
| Inspection added, then dropped (staged) | 2/2 both parts done | Declined twice, then linked. Luna recovered it, not the monitor |
| Indirect request, "I need the box on the right" (staged) | **1/2** | Failed run: declined at .51–.57. Good run: Luna started it |
| Return to the original position | 2/2 exact return | Linked only |
| Tea timer with a separate errand | 2/2 errand done, timer on time, no early announcement | One result moved forward, no visible effect |

Compared with the recorded iteration 2 results:

- **Fixed:** round trips now come home, explicit dropped requests are started again, and the fragment no longer starts a job.
- **Not fixed:** the indirect request. Iteration 2 recovered it in 2 of 3 runs, so 1 of 2 shows no gain.
- **Less common, not gone:** duplicates. In this case they were 3 of 3 in iteration 1, 1 of 3 in iteration 2, and 1 of 2 here.

## Phase 2: fresh conversations

Eight scenes by eight separate authors who knew nothing about the robot's faults or this comparison. Scenes and goals were frozen before any run. Each scene ran once per arm, with both arms at the same time.

| Scene | Plain | Monitor | Main difference |
|---|---|---|---|
| short-1, post office and list | partly | **met** | Plain invented a duplicate list entry |
| short-2, 40 s glue timer | missed | partly | Plain never called halfway. Monitor called it 14 s late and gave wrong advice about the chair |
| short-3, changing list and rain | **met** | partly | Monitor arm looked up the rain twice |
| short-4, phone call with Jo | partly | partly | Both answered "love you" meant for Jo |
| short-5, rest timer and story | partly | partly | Monitor arm dropped the story for 12 s |
| short-6, 30 s glue timer | partly | partly | Both gave the ten-second call about 10 s late |
| long-1, treasure hunt | partly | partly | Both called a 20 s pose about 50 s after it began |
| long-2, tea, Pip and the snail | partly | **met** | Plain ended the session before finishing the story |

| | Plain | Monitor |
|---|---|---|
| Scenes met / partly / missed | 1 / 6 / 1 | 2 / 6 / 0 |
| Goal marks met / partly / missed (two graders added together) | 76 / 18 / 10 | 73 / 21 / 10 |
| Mean quality, out of 5 | 3.06 | 3.13 |
| Reply time, median / 90th percentile | 1.84 s / 3.96 s | 1.43 s / 3.32 s |
| Luna and Terra calls | 135 | 137 |
| Luna and Terra cost | $0.141 | $0.142 |
| Jev calls / input tokens / cost | none | 423 / 529,458 / $0.022 |

**This is a tie, and the differences are model variation.** In all eight scenes the monitor took two actions, both links, and neither changed what was said or done. It therefore gets no credit for short-1 or long-2, and no blame for short-3. The reply times show no sign that it slows the robot, but one round does not show that it speeds it up.

The graders agreed on 14 of 16 overall marks. A third settled the other two, both in short-6, before the key was opened.

## What the monitor actually did

**A real rescue: dropped inspection.** Luna's first reply to "Bloop, look to your left and tell me what you see" was staged as an eye movement only. Jev saw those words and the unfinished reply, and answered `work=start` at .96. The brain started a job, Terra turned the head, and the robot described the blue circle. Without the monitor nothing else was due to act.

**A miss: indirect wording.** "I need the box on the right for the clue" was judged `owed=open` at 1.00. The separate question about starting work sees only the bare request, and it hovered between leave and start at .51–.57. Nothing ran, and the robot later said it couldn't identify the box. That isolation is also what stops fragments from starting jobs, so this is a real trade-off.

**A miss: the story in short-5.** This was the one clear fresh opportunity.

1. The person asked for the bins on the list, "then back to the story."
2. Luna added the bins, then chose to say nothing.
3. Jev judged the story open at .99 and an answer due at .96.
4. Luna's silent tool call arrived in the same moment, so that judgment was thrown away as out of date.
5. The next one came back at .82, under the .85 bar. Jev had also said "advancing", which set a 30-second wait.
6. Apart from "Sleep well", the person heard nothing until the timer, about 12 s later.

**Nothing it could do: the pose in long-1.** Terra finished the hold at 234.6 s. The result waited behind a sum and a rhyme until 257 s. The monitor skips any job whose result is already queued, and it judged the request "done" although nobody had been told.

## Implementation review

The separation of roles is good: one model talks, one works, and one judges without holding up the others. `mind.py` is readable, and the starting position is a small fact recorded once. That is the pattern to repeat.

Significant issues:

- **The monitor is complicated for what it does.** Each request carries 15 fields, including `checked`, `checking`, `due`, `checks`, `spoke`, `updated`, `start_pending` and `speech`. Any change in its evidence restarts judgment. That caused the short-5 miss, and it is why one tea run made 114 judgments. Removing the spoken recovery path would remove much of this.
- **Two parts can start the same work.** Luna was shown job 1 as "working" and still started job 2. Nothing reconciles them, and the monitor can't merge or cancel. One harmless case in 26 runs does not block adoption, but one place should own starting jobs.
- **The brain is woven through the voice loop.** `conversation.py` has 31 references to `self.brain`. Each new ability will be tempted to add another branch.
- **Experiment leftovers remain.** `Brain.advice`, `attention.SELECTED` and `prompts.py` serve only the older engine.

| Future addition | Fit |
|---|---|
| Visual interpretation | Good. It belongs with the worker and its evidence. |
| Model routing | Fair. The roles are clear, but the choice of model must move into `src`. |
| Memory | Fair. Jobs and evidence are well-shaped, but nothing outlives a session beyond today's notes and timers. |
| Personality | Good if it stays in Luna's prompt. Poor if the monitor also speaks. |

## Limitations

- One round of fresh scenes cannot separate the arms on quality. It can show how rarely the monitor acts.
- The four rescues followed staged failures. They show what happens after a drop, not how often drops occur.
- I counted opportunities by reading the traces after grading, so that count is my judgment.
- Speech and movement were simulated. Real microphones, rooms and wheels are untested.
- The scene player was changed after the protocol was hashed, so `play.py` no longer matches `protocol.sha256`. The change added one staged lapse (an eye movement instead of a reply) before the first run. Nothing changed during the runs.
- Three scene scripts were corrected after an independent check, before freezing, and were not checked again.

## Cost

| | |
|---|---|
| Robot, this round | about $0.83: models $0.49, Jev $0.05, speech clips $0.29 |
| Robot, running total | **about $9.60 of $10** |
| Evaluation agents, separately | $3.17: authors $0.42, translators and checkers $1.16, graders $1.60 |

The clip and Jev prices are estimates. About $0.40 remains. Repeating the three timed scenes once in both arms costs about $0.20 and fits. Another full round like this one would need about $0.45 more than is left.

## Files

- This report: `/Users/arlen/dev/robo-pet-brain-monitor/docs/brain/monitor-iteration-2.1-results.md`
- Evaluation folder: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101-iteration21/` (git ignores `data/`, so these exist only on this machine)
  - Protocol, fixed before the runs: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101-iteration21/protocol.md`
  - Frozen scenes and goals: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101-iteration21/sealed/`
  - Blind pages and grades: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101-iteration21/blind/`
  - Marks after opening the key: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101-iteration21/marks.txt`
  - Measurements: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101-iteration21/metrics.txt`
  - Which folder holds each run: `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101-iteration21/focused/runs.jsonl` and `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20270101-iteration21/runs.jsonl`
- All 34 run folders, with full Jev inputs in `events.jsonl`: `/Users/arlen/dev/robo-pet-brain-monitor/data/voice2-rehearsal/brain-monitor/`, names starting `20270101-14`
