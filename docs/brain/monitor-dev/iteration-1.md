# Iteration 1, January 1

Branch brain-monitor. Original evaluation committed at ee7598a. The previous scored scenes are now development material. No new comparative score.

Jev decides whether a request remains open. Its progress assessment sets the next check interval. Physical work and speech are separate choices. A confident start on an open request takes precedence over speech. If busy, defer until free and discard the decision when the evidence changes. A later unrelated question no longer vetoes a start. Stop still clears everything. Conversational withdrawals like “forget it” depend on Jev understanding the recent context.

A working job can get one reconsideration before planning or before dispatching actions. Terra can still decide to retry. A finished result goes through ordinary delivery. The monitor can promote a queued result, recover missing speech, explain a block, ask for clarification or give a delay update. A delay update preserves the opportunity to deliver the answer. See monitor_action, monitor_declined, monitor_deferred and monitor_stale in events.jsonl.

## Development checks

Replayed all 655 recorded judgment states twice and verified input equality. The first formulation mixed speech recovery into the physical choice. It recommended physical work for a timer question and missed the start threshold for the story. The second separated these decisions. It cleared .85 on the dance, story and each of the three previously missed inspection scenes at least once. The final 72 open, confident start recommendations covered eight distinct scene/request combinations, many repeated. Eleven open replan judgments involved working jobs. These are decisions on frozen histories. Timing, dispatch and downstream outcomes require live testing.

Local evidence in /Users/arlen/dev/robo-pet-brain-monitor/data/monitor-iteration1/ includes both JSONL files and the first prompt. Two successful sets used 1,788,234 input and 262,950 output tokens combined. Provider failures during the second replay were retried. Jev dollar cost unknown. To replay the current prompt with JEV_API_KEY set, use a fresh output path. This spends credits.

```sh
cd /Users/arlen/dev/robo-pet-brain-monitor
source /Users/arlen/dev/robo-pet/.venv/bin/activate
PYTHONPATH=src:tests python3 docs/brain/monitor-dev/reevaluate.py data/monitor-iteration1/new.jsonl
```

Two unpaired simulator pilots under data/voice2-rehearsal/brain-monitor/ cost about $0.023 excluding Jev.

- 20270101-114247-monitor-brain_blocked_in_silence explained the block at 13.82 s, reconsidered at 26.06 s and still retried.
- 20270101-114331-monitor-inspect used inspect.txt. After eye movement alone, Jev recovered the older inspection at 11.61 s while Bloop answered arithmetic. Luna had already queued an inability claim in the arithmetic reply. It played at 14.20 s despite Terra finishing at 14.11 s. The correct blue circle report followed at 18.87 s. This exposes a playback issue outside monitor-initiated speech.

Local regression groups passed 300 tests with 75 skips. Use fresh scenarios for any further independent evaluation.
