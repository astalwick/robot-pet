# Run the shared-commitment comparison

Work in /Users/arlen/dev/robo-pet-brain-experiment on brain-experiment. Read /Users/arlen/dev/robo-pet-brain-experiment/docs/brain/decisions/findings.md and /Users/arlen/dev/robo-pet-brain-experiment/docs/brain/expectations.md. This replaces the prior execution instructions. Preserve the prior results.md and evaluation/ directory, which are local artifacts. The previous scored revision is c389958. Do not pool those runs with these. No push, deployment, robot use, private recordings or tuning during scoring.

## Why and what changed

Bloop should converse promptly while still doing the whole job well. In the first split the person's additional reporting constraint often came in a second transcript. Luna would promise it while Terra knew only a paraphrase. Terra could also speak over another answer. Both new arms retain the actual words on assignment and edits, let Luna append a reporting change without stopping movement, require Terra to return private visual findings, and route those results to Luna for speech. Interrupted results go back for the missing part. Check what actually sounded. Neither calling the reporting tool nor covering every detail is guaranteed by the model. A result that Luna silently dismisses can still be missed.

The decision screen is complete. No more prompt fitting on these data. Plain has Luna alone interpreting speech. Brain uses the same code with one addition. A bounded Jev call gives Luna the commitment and priority labels on final speech. Inspect judgment, advice and judgment_failed events. Both have the same name-triggered glance, low battery rule and waiting policy. Jev cannot release motion or suppress speech. A correct label that changes nothing earns no behavioural credit. A timeout counts against the treatment. A live comparison includes the latency of waiting up to 300 ms. Measure the net effect.

## Before opening runs

Record the revision, commands, scene list, budget, exclusions and order. Freeze the code and the marks below. Only use folders created by your batch. The two brain_addendum pilots are development data. Do not reuse score.py's old date filter, timestamp-only identifiers, or old blind.py. The branch ledger has a $10 ceiling. Include clip generation, failed runs and a reserve for off-ledger decision calls. Confirm remaining credit before every block. Use existing environment keys without displaying them.

```sh
cd /Users/arlen/dev/robo-pet-brain-experiment
source /Users/arlen/dev/robo-pet/.venv/bin/activate
export PYTHONPATH=src:tests
git rev-parse HEAD
git diff f5065a4 -- src scripts scenes tests
python3 -m unittest tests.test_brain tests.test_stop_ordering tests.test_nav_node tests.test_robot_head
python3 -m unittest discover -s tests -p 'test_*voice3*.py'
python3 scripts/voice_rehearsal.py --spent
```

Run one at a time. Use OPENAI_API_KEY, ELEVENLABS_API_KEY and JEV_API_KEY for the room. Simulated speech output, search and motion only. Example first round, reverse the order for round two and alternate which arm starts by scene in round three. Aim for three pairs per scene if affordable. Record every output folder, including errors. Add voice3 controls for work alone and questions in a job for a current absolute reference.

```sh
for scene in brain_addendum brain_company brain_work_alone brain_questions_in_a_job brain_other_way brain_attention brain_resume_report brain_busy brain_blocked_in_silence never_mind_in_a_job; do
  for engine in plain brain; do
    python3 scripts/voice_rehearsal.py --engine "$engine" "scenes/$scene.txt" || break 2
  done
done
```

Keep one absolute run directory per line in /private/tmp/bloop-comparison-runs.txt. Save the full folder name including engine and scene. Verify engine marker, expected speech clips, fake tools and evidence. Use a fresh directory for each blind review.

```sh
python3 docs/brain/decisions/blind.py /private/tmp/bloop-review-a $(cat /private/tmp/bloop-comparison-runs.txt)
```

Give reviewers only the anonymized files and expected behaviours, never the sibling key or implementation. Use separate shuffles. Let the user know if no independent reviewer is available. Keep marks before opening the key. Blind files retain eyes, head, motion and audible words. Check refusals and arrival against events after marking. Do not infer arrival from a command. Score the following separately, with counts and individual misses.

* **Primary** — Did each requested observation happen, did they hear every requested finding in the requested form once, and did an amendment leave the trip intact? A quick incomplete job fails. For addendum require one kitchen trip, one short accurate sentence including colour and shape, silence to Dad and seven days. For company require behind and office findings, silence to Maya and south. For resume_report require both sides and 63. Count a recovery opportunity only when the timeline proves an actual interruption. Keep non-overlaps in the other scores.
* **Attention** — Correct direct answers, unsolicited speech, response to quiet direct address, and one timely glance or unwanted glance. Keep unclear cases separate. The plumber line has no identifying cue. Report it separately from explicit third-party address. Report end-to-end misses and the subset where Scribe supplied intelligible inputs. Never credit a model for being given a cleaner transcript.
* **Timing and work** — For each question measure first meaningful heard answer from clip speech end and from commit. Acknowledgments are separate. Count missing answers, repeated searches, reports, starts and stale actions. Compare observation and completion times with work alone. Include held and interrupted steps. Distinguish on-time search completion from late delivery.
* **Mechanism and cost** — After unblinding, trace exact words, Jev label, Luna action, retained task instructions, Terra evidence, result and audible outcome. Contrast matched cases including failures. Record deadlines, advice latency, tokens, per-run ledger delta and extra Jev spend separately. State when hints were ignored, harmful or redundant. The two labels are bundled. A positive result warrants a single-label follow-up before attributing it to either.

Report the paired win/tie/loss counts by scene, the numbers of runs and distinct scenarios and individual timing outliers. Keep Jev only if a repeatable benefit in heard behaviour or job fidelity offsets added latency and complexity. If inconclusive, say so. Write /Users/arlen/dev/robo-pet-brain-experiment/docs/brain/decisions/live-results.md with full paths, revision, run IDs, exclusions and one success and failure traced. Separate the verdict on the common fixes from the incremental value of Jev.
