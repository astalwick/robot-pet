# Execution monitor handoff

Work in /Users/arlen/dev/robo-pet-brain-monitor on brain-monitor. Candidate code 4ec1f95, base 809dfdf. Simulator only. The next job is independent evaluation. No scored cases have been opened or authored here.

Read /Users/arlen/dev/robo-pet-brain-monitor/docs/brain/execution-monitor-plan.md for the protocol. Give independent scene authors only the contents of /Users/arlen/dev/robo-pet-brain-monitor/docs/brain/household-scenes.md and their assigned perspective. Keep this file and development results away from authors, curator and blind graders. Recruit them in fresh contexts. The implementation preceded independent scene collection, so keep the candidate fixed while constructing the pool. Record that ordering.

## What to exercise

Compare --engine plain with --engine monitor on the same revision. Both use the split. The latter launches four questions together on outstanding requests while conversation and work proceed. Check events.jsonl for judgment, monitor_check, monitor_stale and monitor_action, then verify actual dispatch and audible words. Neither arm should use synchronous advice. Shadow is development only.

Jev can promote a result, request a missing answer, explanation or clarification, start unclaimed work or force a worker to reconsider a repeated action before dispatch. No worker waits for a pending verdict. A missed dispatch boundary is a real limitation. Start requires the latest request, no active task, missing progress and at least .85 on start. Reconsideration requires an exact repeat of the most recent action and arguments. Looking around first can allow another attempt. Speech waits for an opening. It cannot evict a hanging model call. Recent audible history is bounded, so watch for repeated answers or obligations lost across turns.

## Development evidence only

Ten selected simulator prefixes, two formulations, with and without history, two iterations. See initial.py, replay.jsonl and revised.jsonl here. The same developer saw both rounds. Separate questions could request both a replan and an explanation. Clarifying actual camera work versus eye movement changed a missed start to .95 on start. These probes informed development and cannot estimate accuracy. replay.py uses the current prompts and old room folders, so it makes fresh paid calls.

Seven excluded pilots are under /Users/arlen/dev/robo-pet-brain-monitor/data/voice2-rehearsal/brain-monitor/ with prefix 20261231-. Read timeline.txt alongside events.jsonl. Runs originated in a temporary development checkout. The first five preceded the final scheduling and heard-history changes. All preceded the last change preventing an interrupted synthetic recovery from requeuing.

| Start | Observation |
| --- | --- |
| 121351 | Shadow suggested replan and explain on a block. No authority. |
| 121424 | Plain went quiet after the block at 12.27 s. |
| 121447 | Interrupted report, arithmetic answered, recovery at 25.47 s. Check partial repetition in the resumed finding. |
| 121456 | Monitor explained at 14.05 s after block at 12.27 s. Retried. |
| 121533 | Long bundled reply. Two redundant interventions after facts were heard across turns. Added recent audible context and revalidation. |
| 121746 | Block at 12.27 s, explain action at 12.83 s, audible at 13.97 s. Retried after looking around at 17.58 s. |
| 121818 | Answer intervention at 35.01 s. Arithmetic committed 37.08 s, answer began 38.44 s. One inspection report, then tide answer at 55.03 s after question at 28.47 s. No proof the intervention was needed. |

Room ledger $0.07459 plus prior $4.73352. Count both toward $10 and allow for untracked spend. Jev usage separately recorded across 82 room judgments (123619 input and 16313 output tokens, median 146 ms) and 80 replay judgments (69804 input tokens, output usage missing). Check billing before committing the run budget. Cached synthetic clips and voice.json are present.

## Before unsealing

1. Verify clean source against 4ec1f95, settings, prompt and scene hashes and budget per the plan. Run the commands there. The two local test groups passed 295 tests with 75 skips. The ten-minute check uses virtual time. It does not establish long-session behaviour with real providers. Exercise a sustained job, amendment, interruption and history fold together before scoring.
2. Complete paired preflight on the final revision for a familiar job and a controlled disruption. Verify ordinary delivery survives interruption and synthetic recovery gets one chance. Check no synchronous advice, no unsolicited work, no stalled speech, and compare calls and costs. Missing-work recovery has scripted coverage. Live pilots mainly exercised speech. Keep preflight out of scores.
3. Freeze before release. Run regression, resilience, unseen and extended sessions separately as specified. Judge what the person heard and what Bloop accomplished, including damage from unnecessary interventions. Report missed opportunities, latency from human input and from evidence availability, costs and run IDs. Keep long sessions represented if the budget limits replication. Return full paths. No deployment, merge or push.
