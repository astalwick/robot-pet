# Run and judge the Bloop experiment

Work in /Users/arlen/dev/robo-pet-brain-experiment on brain-experiment. Record git rev-parse HEAD and keep it fixed. Leave the main checkout and previous voice3-exp experiment alone. No push, merge, deployment, robot, private audio or tuning during scoring.

Read /Users/arlen/dev/robo-pet/docs/plans/2026-12-30 - Robot brain experiment.md and /Users/arlen/dev/robo-pet-brain-experiment/docs/brain/expectations.md first. The question is whether Bloop does complex work well *while* conversing naturally, and whether fast contextual judgments make a perceptible difference.

## What is ready

Use the same checkout and room for all four conditions. voice3 uses the original e97a3ae behaviour, prompt adds only the answer-first line. plain has Luna handling conversation and lookups while Terra works independently from task evidence and photos. brain adds Jev for partial glances, early release of a held step and volunteering physical changes. Both split modes retain physical observations. Compare the split to both controls and isolate Jev against plain. A battery announcement alone cannot establish that Jev beats a threshold rule.

Read src/brain/mind.py and attention.py. While someone speaks, thinking continues but the next step waits. A confident Jev continue plus answer/ignore can release it before Luna finishes. Check for stale actions on a mistaken judgment. Luna alone edits intentions. Local stop still wins. Goodbye pauses work. Reattachment is tested in memory only. The room runs one session. Look for reports lost to interruptions, unnecessary talk, repeated pictures, expensive long photo histories and wrong orientation. The room battery stimulus changes percentage only.

All 12 existing runs in data/voice2-rehearsal/brain-experiment through 20261230-231903 are development pilots. Exclude all from scoring. Before 231635 the selector was broken. Later pilots showed a battery warning before speech, a picture retrieval loop and a dropped tide answer. Since then the worker gets all task pictures and no retrieval tool, the talk prompt no longer requests a task checklist, and completed lookups stay queued through a new question. Silent delegation now releases the speaker. Verify these changes with fresh runs. No comparative verdict yet.

## Execution

Use the existing worktree with ignored fixtures, cached clips and ledger intact. In a shell with OPENAI_API_KEY, ELEVENLABS_API_KEY and JEV_API_KEY available, never print keys.

```sh
cd /Users/arlen/dev/robo-pet-brain-experiment
source /Users/arlen/dev/robo-pet/.venv/bin/activate
export PYTHONPATH=src:tests
python3 -m unittest tests.test_brain tests.test_stop_ordering tests.test_nav_node tests.test_robot_head
python3 -m unittest discover -s tests -p 'test_*voice3*.py'
python3 scripts/voice_rehearsal.py --spent
```

1. Do Stage A from the brief before scoring. This is outstanding. Use /Users/arlen/dev/bloop-jev-replay/results and /Users/arlen/dev/robo-pet/data/voice2-rehearsal/voice3. Write expectations before replay, walk the historical prefixes, use saved judgments only for identical inputs and questions. The live questions differ from earlier replay labels. Mark missing judgments as unavailable or obtain fresh decisions on synthetic prefixes within budget. No counterfactual outcomes.
2. Start Stage B with one round below. Check the engine event for the actual brain and Jev flags and inspect calls and audible words. Record cost and estimate the rest. The inherited ledger started at $1.145 and stood at $1.701 after development, including failed runs. Keep the $10 branch limit, leave headroom and account for Jev separately using judgment events and provider usage. Use simulated speech output and search. New input clips and live models cost money.

```sh
for engine in voice3 plain prompt brain; do
  python3 scripts/voice_rehearsal.py --engine "$engine" scenes/brain_questions_in_a_job.txt || break
done
```

3. Repeat with reversed then rotated order for three rounds. Substitute brain_questions_when_idle and brain_work_alone as controls. Run brain_other_way, never_mind_in_a_job, brain_attention, brain_blocked_in_silence, brain_in_the_way and brain_power across voice3, brain and plain. Reserve brain_busy for the final untouched comparison. Repeat revealing pairs as affordable. Keep all misses and itemize any invalid runs. A blocked scene only tests blocking if the trip actually started. Check the timeline.
4. Under data/voice2-rehearsal/brain-experiment each new folder has timeline.txt, events.jsonl, asks.jsonl, calls.jsonl and summary.json. Blind the timelines by removing engine, model, internal events and paths before judging. Score audible answers from speech end (input clip speech offset plus start) and commit, work correctness from actual picture and motion events, cutoffs and omissions from playback. Separate search completion from time waiting to speak. Use reconciled totals. Include Jev failures, latency, early releases and actual actions before Luna's decision.
5. Write /Users/arlen/dev/robo-pet-brain-experiment/docs/brain/results.md per the brief. Include run IDs, costs, exact commands, individual times and failures, one success and failure traced event by event, separate recommendations on the split and Jev, and the smallest next test. Give Arlen absolute paths. Leave the code frozen.
