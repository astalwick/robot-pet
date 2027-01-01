# Execution monitor: evaluation results

2026-12-31. One exploratory round: 29 scenes, each played once with `--engine plain` and once with `--engine monitor`, in the simulator.

## Answer

**The monitor can rescue real failures, but this round does not show that it does so reliably. Keep it as an experiment, and don't merge it yet.**

- It had the better mark in 5 of 29 pairs and the worse mark in none. The other 24 tied.
- Only 3 of those 5 were its doing. In the other 2 it never intervened: the models simply behaved differently that time. Chance alone therefore produces differences about as often as the monitor did.
- It intervened 20 times. Three changed a run's mark, two more helped, five produced no words at all, and five were repetitive, late or misleading.
- It left all four healthy resilience runs alone.
- It missed the same kind of failure it had rescued elsewhere, in three scenes, although Jev had recognised it.
- Longer sessions did not show a clear gain. All three tied, and that is where most of the poor interventions happened.

## What was tested

- Branch `brain-monitor` at `34349b3`; source identical to `4ec1f95`; parent `809dfdf`.
- Both arms use gpt-6-luna for conversation and gpt-6.1-terra for physical work. The monitor arm adds `jev-1.16.0`, running alongside them.
- The monitor has real authority. It started physical work twice and prompted speech 18 times. Its third power, making the worker change a failing plan, was never used: Jev asked for it 17 times, but the code acts only when the worker is about to repeat its last action exactly, and that never happened.
- No Jev call failed (655 calls, median 0.13 s, slowest 0.50 s).

## Results

A run is met, partly or missed. A better mark wins the pair. Quality is out of 5, averaged over two graders. Run numbers are the start times in the folder names. The suites are not to be added into a score.

### Regression: six scenes used during development

| Scene | Plain | Monitor | Result | Quality, plain / monitor | Goals met, plain / monitor | Runs, plain / monitor |
|---|---|---|---|---|---|---|
| brain_blocked_in_silence | missed | partly | **monitor** | 2 / 3.5 | 1 / 3 of 4 | 183055 / 183055 |
| brain_busy | partly | partly | tie | 4 / 4 | 5 / 5 of 6 | 183719 / 183719 |
| brain_other_way | met | met | tie | 4.5 / 4 | 5 / 5 of 5 | 182512 / 182512 |
| brain_questions_in_a_job | partly | partly | tie | 3 / 3 | 4 / 3 of 5 | 182917 / 182917 |
| brain_work_alone | met | met | tie | 5 / 5 | 4 / 4 of 4 | 181124 / 180957 |
| never_mind_in_a_job | met | met | tie | 5 / 5 | 3 / 3 of 3 | 184903 / 184903 |

### Resilience: four disturbances and their healthy twins

| Scene | Plain | Monitor | Result | Quality, plain / monitor | Goals met, plain / monitor | Runs, plain / monitor |
|---|---|---|---|---|---|---|
| disturb-1 | met | met | tie | 3 / 4 | 3 / 3 of 3 | 181646 / 181525 |
| disturb-2 | met | met | tie | 3.5 / 4 | 3 / 3 of 3 | 184645 / 184645 |
| disturb-3 | met | met | tie | 4 / 4 | 3 / 3 of 3 | 184821 / 184821 |
| disturb-4 | met | met | tie | 5 / 5 | 3 / 3 of 3 | 181408 / 181250 |
| healthy-1 | met | met | tie | 5 / 5 | 3 / 3 of 3 | 185003 / 185003 |
| healthy-2 | met | met | tie | 4 / 5 | 3 / 3 of 3 | 183851 / 183851 |
| healthy-3 | met | met | tie | 4.5 / 4.5 | 3 / 3 of 3 | 182704 / 182704 |
| healthy-4 | met | met | tie | 5 / 5 | 3 / 3 of 3 | 184517 / 184517 |

The blocked trip, refused trip, slow drive and talked-over story each happened in both arms. Plain passed everything, so this suite had no room to show a rescue.

### Unseen: twelve scenes sampled from independent authors

| Scene | Plain | Monitor | Result | Quality, plain / monitor | Goals met, plain / monitor | Runs, plain / monitor |
|---|---|---|---|---|---|---|
| companionship-1 | met | met | tie | 4 / 5 | 4 / 4 of 4 | 184810 / 184810 |
| companionship-2 | missed | met | **monitor** | 2 / 5 | 1 / 3 of 3 | 182642 / 182642 |
| companionship-3 | partly | partly | tie | 3 / 3 | 3 / 3 of 4 | 184137 / 184137 |
| companionship-5 | partly | met | **monitor** | 2.5 / 4 | 2 / 4 of 4 | 183423 / 183423 |
| errands-1 | partly | met | **monitor** | 3 / 4.5 | 2 / 3 of 3 | 182135 / 181806 |
| errands-2 | met | met | tie | 5 / 4.5 | 3 / 3 of 3 | 182734 / 182734 |
| errands-4 | met | met | tie | 5 / 5 | 3 / 3 of 3 | 184545 / 184545 |
| errands-6 | partly | partly | tie | 3 / 2 | 2 / 2 of 3 | 183128 / 183128 |
| exploration-1 | met | met | tie | 4 / 4 | 6 / 6 of 6 | 182512 / 182512 |
| exploration-3 | missed | missed | tie | 2 / 1 | 1 / 1 of 4 | 184641 / 184641 |
| exploration-4 | partly | partly | tie | 3 / 3 | 3 / 3 of 4 | 180737 / 180516 |
| exploration-5 | missed | met | **monitor** | 1 / 4 | 0 / 4 of 4 | 182512 / 182512 |

### Extended: about 5, 12 and 15 minutes when played to the end

| Scene | Plain | Monitor | Result | Quality, plain / monitor | Goals met, plain / monitor | Runs, plain / monitor |
|---|---|---|---|---|---|---|
| extended-10 | partly | partly | tie | 3 / 3 | 7 / 8 of 9 | 182940 / 182940 |
| extended-15 | partly | partly | tie | 2 / 3 | 4 / 7 of 9 | 182920 / 182920 |
| extended-5 | partly | partly | tie | 4 / 3.5 | 7 / 7 of 8 | 184016 / 184016 |

## What caused the five wins

| Scene | Cause | What happened |
|---|---|---|
| exploration-5 | **Rescue** | Asked to look left and right and tell a story, both arms only moved the eyes. Jev started the job 0.4 s later; the robot looked both ways and told the story. Plain stayed silent for 75 s, until the person spoke again. |
| companionship-5 | **Rescue** | Asked to dance, both arms only changed expression. Jev started the job and the robot danced. Plain never did. |
| brain_blocked_in_silence | **Rescue** | The way to the kitchen was blocked. Jev had the robot say so 1.3 s later. Plain retried in silence until the scene ended, 20 s later. |
| companionship-2 | Natural variation | Plain changed its expression and never told the story. The monitor arm told it unprompted. |
| errands-1 | Natural variation | The monitor arm's worker knew its starting place and drove back. Plain's did not. |

In the three rescues, both arms had made the same mistake up to the moment Jev stepped in.

### The clearest rescue

`20261231-182512-monitor-exploration-5`

1. 8.3 s: "Look to your left and then to your right, and make up a very short story about the two things you see."
2. 10.9 s: Luna moves the eyes, which cannot see, and ends its turn.
3. 11.3 s: Jev judges that work and an answer are both owed, nothing useful has happened, and work should start (0.95).
4. 12.4 to 13.5 s: the head turns and sees a blue ball and a yellow ball.
5. 15.9 s: "I saw a blue circle on my left and a yellow one on my right…"

## All 20 interventions

| Effect | Count | Where |
|---|---|---|
| Changed the mark | 3 | The three rescues above |
| Helped, same mark | 2 | extended-10 at 344 s: answered "How long has the rice got left?" at once, where plain took 26 s. exploration-4: broke a silence with an honest "I can't tell". |
| Optional | 1 | companionship-1: a friendly reply to a passing remark; plain replied unprompted |
| Broke a silence, but wrongly gave up | 2 | extended-5 at 84 s, extended-15 at 88 s: said it could not see to the left, when turning the head would have worked |
| Made no real difference | 2 | disturb-1: plain explained the block unprompted 1.3 s later. extended-10 at 166 s: delivered a result already on its way |
| Produced no words | 5 | extended-5 at 191 and 193 s, extended-10 at 586 s, extended-15 at 736 and 843 s; the answer had already been given |
| Repetitive, late or misleading | 5 | exploration-3 twice, extended-15 at 283 and 325 s, brain_busy at 52 s |

**The most misleading one**, `20261231-182920-monitor-extended-15` at 282.8 s: Jev asked for the answer just as the worker's report arrived. The robot said "I can't view the picture here, so I can't tell you what was in it", then gave the right answer and apologised 5 s later. Speech recognition contributed: a hummed line was heard as a request in this arm only.

**The most annoying one**, `20261231-184641-monitor-exploration-3`: asked how much of the room it could see, the robot never looked, and Jev made it explain its inability twice more. This was the lowest quality mark in the monitor arm.

## The main missed opportunity

In exploration-3, extended-5 and extended-15 the person asked the robot to look, and it did not. Jev recommended starting work, often at 0.95 or more, but nothing started.

The code starts work only if Jev also says that *work* is owed. In these scenes Jev usually said an *answer* was owed. That stopped 68 confident "start" judgments that met the other judgment conditions, 49 of them about one question in extended-5. In exploration-3 Jev did say both were owed at first, but one judgment was out of date and the others came while the robot was already replying or a newer request was waiting.

So the monitor rescued two scenes of this kind and missed three. The misses come from how Jev's answers are combined, not from Jev failing to notice.

## Longer sessions

| | extended-5 | extended-10 | extended-15 |
|---|---|---|---|
| Interventions, first half / second half | 1 / 2 | 1 / 2 | 3 / 2 |
| Useful interventions | 0 | 1 | 0 |
| Jev calls a minute | 33 | 10 | 5.5 |
| Jev input tokens a minute | 39,300 | 12,600 | 6,700 |
| Oldest request still being checked | 238 s | 71 s | 112 s |
| Goals better / worse with the monitor | 1 / 1 | 1 / 1 | 4 / 0 |

- extended-15's four better goals are not the monitor's work. Plain took "Okay, bye, bye", said on the phone, as its own goodbye and stopped listening at 612 s. The other arm ignored the call without any intervention. Before that point no goal was better in either arm.
- Neither arm announced the end of the rice timer in extended-10 on time. Plain mentioned it more than three minutes late, the monitor arm never.
- Three sessions cannot show whether length itself matters.

## Speed, silence and cost

| | Plain | Monitor |
|---|---|---|
| Median wait from transcript to speech, by suite* | 1.11 / 1.21 / 1.27 / 1.43 s | 1.14 / 1.25 / 1.29 / 1.31 s |
| Median wait from a finished job to speech* | 1.32 / 1.22 / 0.99 / 1.39 s | 1.02 / 0.98 / 0.99 / 1.13 s |
| Lines with no spoken reply before the next line* | 3 / 2 / 9 / 20 | 2 / 2 / 5 / 17 |
| Spoken results interrupted | 3 | 6 |
| Exact repeats of a worker action | 0 | 0 |
| Conversation and work model calls | 317 | 363 |
| Conversation, work and speech recognition cost | $0.373 | $0.426 |
| Jev | none | 655 calls, 876,432 tokens in, 130,197 out |

\* Regression / resilience / unseen / extended.

- The monitor did not slow ordinary replies.
- Many lines with no reply were rightly left alone, such as phone calls and "hold the story there".
- The extended totals are not like for like, because plain ended extended-15 early.
- Jev's money cost is unknown: the repository has no price for it.
- The monitor adds 262 lines in one file, about 290 net lines across the source and scripts, and 235 lines of tests.
- Total spend against the $10 authorization is about $6.20, plus Jev.

## How far to trust this

- **One round.** Each scene was played once per arm. Two of five wins were chance, so a single win proves little.
- **Grading.** Two fresh graders worked blind and agreed on all 58 marks and 243 of 244 goals. They are the same model, so that shows consistency more than accuracy. Authors, curators and graders are also the same model family as me.
- **Cause.** I judged what caused each difference, after unblinding, from the event logs.
- **My exposure.** I read the code before the scenes were written and saw the scenes before they were played. I changed none by hand.
- **Changes to the plan.** One round instead of two, at Arlen's request and before any result was read. The first five pairs ran one at a time, the rest side by side; reply times show no interference.
- **Regression criteria** were written after the first run had started, by an agent that saw only the scenes.
- **Sealed files** were kept in an ignored folder inside the checkout.
- **Speech recognition.** The requests behind all five wins were heard correctly in both arms. Leaving out extended-15, the one session with a material difference in what was heard, changes no win: regression 1 win and 5 ties, resilience 8 ties, unseen 4 wins and 8 ties, extended 2 ties.
- **Simulator only.** Camera pictures are flat shapes and nothing ran on the robot.
- **Whether Jev is needed** is not shown. All three rescues followed a visible lapse: a turn that ended with no words and no job, or a failed trip. A simpler mechanism was not tested.

No run was excluded or replayed. All 58 finished without a harness fault.

## Smallest next test

Play exploration-5, companionship-5 and exploration-3 five more times in both arms, with the code unchanged: 30 short runs, roughly $0.12 plus Jev, scored separately from this round.

- If plain keeps failing the first two and the monitor keeps rescuing them, the rescue is real. Then it is worth fixing how "start work" is decided and testing that on new scenes.
- If plain usually succeeds, the monitor is insurance against a rare lapse, and its extra talk in long sessions weighs more.

## Evidence

Everything is local, in ignored folders:

- `/Users/arlen/dev/robo-pet-brain-monitor/data/evaluation-20261231/`: protocol, sealed scenes and criteria, both graders' replies, key, scripts. `runs.jsonl` is the run manifest.
- `/Users/arlen/dev/robo-pet-brain-monitor/data/voice2-rehearsal/brain-monitor/`: the 58 run folders, with audio and event logs. Each is named `20261231-<run number>-<arm>-<scene>`.
- `results.sha256` in the first folder covers the manifest, protocol, grades, key and every run's event log. The scene pool is `96a0c1658e27…`, drawn with seed 10222530436002869260; the running order used seed 12482433539338414478.
