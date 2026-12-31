# Where a quick judgment earned a trial

The original replay's “change” did not tell us whether Jev understood a reporting instruction. The new test distinguishes reporting, physical revision, no change and ambiguity. The three decisions get separate scores. No combined robot score.

## Design

I wrote 22 development and 28 test situations before model calls. For speech I changed only the quiet flag to produce matched pairs. Four physical cases per split appear once. This gives 40 and 52 requests per prompt and provider. The test situations were visible to the author who wrote the labels, prompts and rules. The test **responses** were held out. These are small synthetic situations, not an independently labeled corpus. A repeated phrase at two levels is still one phrase. Tasks differ across splits. No results from a future turn, case IDs or labels are in the requests.

Both providers saw the same state, choice descriptions and three prompt versions. SHORT asks directly. CONTEXT explains the distinctions. Both chose to wait on many partials. REVISED distinguishes incomplete wording from an uncertain addressee and clarifies when third-party talk deserves attention. Two initial Luna request formats were rejected before scoring. Marking the input explicitly as JSON resolved this. No scored calls failed. The development comparisons overlap in time. Latency includes network and response serialization. Luna returns JSON at low reasoning effort. Its latency is for a separate classification call, not the cost of a normal reply that already has to happen.

| Development | Commitment /22 | Priority /28 | Reaction /12 |
|---|---:|---:|---:|
| Jev short | 22 | 22 | 4 |
| Jev context | 22 | 26 | 4 |
| Jev revised | 21 | 26 | 11 |
| Luna short | 21 | 16 | 8 |
| Luna context | 22 | 23 | 4 |
| Luna revised | 22 | 27 | 12 |

Both chose REVISED using the prespecified equal-weight mean. See protocol.md, selected.json and frozen.sha256. The revised wording helped both on development gaze, but we ran only the winners on test. We cannot estimate a held-out gain from tuning.

| Test | Commitment /32 | Priority /40 | Reaction /12 |
|---|---:|---:|---:|
| Rule using volume | 20 | 26 | 10 |
| Same rule ignoring volume | 22 | 36 | 12 |
| Jev | 28 | 38 | 11 |
| Luna | 28 | 39 | 10 |

* Commitment. Both recognized every reporting edit and every physical edit (four phrases each, twice). Both also mislabeled four of sixteen unchanged cases. Jev incorrectly assigned work to Bloop for “Alex, tell me what you saw” and interpreted ending a story while continuing to drive as a report change. Luna and Jev each beat the other on only one observation. Never let the label alone mutate a task.
* Priority. Jev got all direct cases, ambiguous cases and urgent body events, but twice wanted attention for the Alex aside. The two extra points over the stronger rule came from recognizing ambiguity at the cost of false attention. There is no evidence here for delegating telemetry to Jev. The live trial uses advice on speech only.
* Reaction. A level-independent rule won. Every positive partial in this tiny test names Bloop. Both live arms use the same name cue on partials that reach the brain. The existing voice front end skips quiet partials. The screen cannot establish how a glance feels.
* Median / p95 seconds were 0.126 / 0.523 for Jev and 1.296 / 3.292 for Luna. Five Jev calls out of 52 exceeded the live wait budget. Across development and test Jev used 112,512 input and 22,159 output tokens. Luna used 59,114 input and 22,473 output tokens (about $0.017 at repository rates). These are outside the rehearsal ledger.

## Recheck offline

From /Users/arlen/dev/robo-pet-brain-experiment/docs/brain/decisions with the project venv active, run

```sh
shasum -c frozen.sha256
python3 compare.py dev
python3 compare.py test
python3 breakdown.py
```

The JSONL files retain each prediction, duration and usage. Numbers refer to physical lines in dev.txt or test.txt, q means quiet. The prompts.py link points to the live source. To reproduce with fresh calls, make a fresh copy of the scripts, input text and resolved prompts without the output files. Run python3 compare.py dev PROVIDER PROMPT for each of jev and luna and each of SHORT, CONTEXT, REVISED. Run python3 freeze.py once, then python3 compare.py test PROVIDER WINNER for each winner. Do not overwrite or extend this scored sample.

## Pilot only, revision f5065a4

Under /Users/arlen/dev/robo-pet-brain-experiment/data/voice2-rehearsal/brain-experiment read timeline.txt in 20261231-001152-plain-brain_addendum and 20261231-001250-brain-brain_addendum. In both runs one trip continued, the task received the exact reporting follow-up, Bloop ignored the question addressed to Dad and said once that it saw a red square. With Jev, the reporting instruction committed at 13.62 s, advice said report/person at 13.79 and Luna attached it at 14.89. Without Jev the same edit committed at 13.76 and was attached at 14.55. All four Jev judgments arrived within budget. Both missed the quiet days-of-the-week question. Scribe transcribed different questions about RNA and age. Count both misses and attribute neither to Jev. This proves the wiring works in this scene. It cannot establish incremental value. Ledger after pilots $3.72 of $10.
