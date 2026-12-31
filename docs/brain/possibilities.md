# What cheap parallel decisions could do for Bloop

The goal is a robot that can do difficult work well while talking naturally. Stay within today's capabilities and a single session. Long-term memory and personality can wait.

The brain owns the current situation, evidence, commitments and authority to act. Conversation is one activity. Jev, Luna, Terra, vision, navigation and ordinary code are tools. Pick them for the decision at hand. A conversation might need careful reasoning. A complex physical job might need no model at all for its next ten steps.

The useful question for each idea is **what work disappears, what can now happen concurrently, or what mistake can we prevent before it reaches the person?**

## What we learned the expensive way

At f5065a4 the brain waited for Jev before asking Luna, then offered Luna two optional labels. In 30 paired rehearsals this added a median 0.12 s to matched correct answers and produced no repeatable improvement in the room. That is evidence against that particular use. It says little about an independent process that can change the course of a task.

TypeSafe describes [evaluating several questions against one shared state in parallel](https://typesafe.ai/pricing) and [experimental image support](https://typesafe.ai/blog/jev-1-14). Measure actual latency, recognition quality, rates and spend for each workload. The roughly 150 ms observed for short text requests tells us little about photographs. The examples below are proposals.

## 1. Get better evidence from the camera

* **Check the view while the head is still there.** Use ordinary image checks for blur, exposure and near-duplicates. Ask whether the requested subject is visible, cropped, obscured, too small or worth a closer view. Retake or adjust once while it is cheap. Save a full reasoning turn and a return trip to the original pose.
* **Search during a sweep.** For “find my red water bottle”, establish the search area once. Sample frames during movement, evaluate candidates concurrently, pause for a better view and give the promising frames to a more capable model for confirmation. A weak negative should not end the search.
* **Select evidence for the next question.** Brain.pursue currently sends all task photos every step. Preserve all originals with pose, location and IDs. Select the useful, distinct views for this step, keeping coverage of every requested direction and easy access to omitted frames. For a comparison, include views of both objects. Test whether this loses small details or causes confident errors.
* **Decide when vision is worth it.** No image call for a purely positional check. For a visual request, use known pose and coverage first. Add semantic image checks when a decision could change where to look, what to retain or whether to stop. Use existing synthetic room pictures for wiring, then varied, approved images with clutter, occlusion and absent targets. Measure views missed, time, calls and false detections.

## 2. Catch bad proposals before executing them

Compare the proposed action or claim against the latest request, the capabilities it requires and the evidence. A decorative eye movement cannot inspect a room. A photograph at 120 degrees does not prove rear coverage. A cancelled destination may no longer be relevant. An accepted trip can still fail.

Check coordinates, action types, stop ordering and explicit failures in code. For a semantic mismatch, withhold the proposal and request one corrected attempt with the specific conflict and evidence. Preserve completed work. Escalate or explain if the conflict persists. Compare prevented mistakes with valid actions incorrectly rejected and extra thinking required.

## 3. Choose reasoning and effort per step

A request can begin with an ambiguous reference, need one expensive plan, then several obvious actions. Assess ambiguity, spatial reasoning, missing evidence and the consequences of a wrong answer. Use the results to execute a known step, select relevant tools or images, choose a model and supported effort setting, or ask a clarifying question. Reconsider after failures. A short “why?” can require more reasoning than a long instruction.

Test routing only where it can skip a call, replace a harder call with a simpler one, or unlock a capability. Include the cost of routing and recovery from a bad route. Check for a missing tool when restricting the available set.

## 4. Notice silent failure and abandoned work

While the worker or speaker is busy, compare what the person expects with actual progress. A long drive can be healthy. A much shorter silence after a direct question can be a failure. A steady stream of tool calls can conceal a loop. Watch for work that never started as well as work that stalled.

Give the brain authority to wake conversation with a concrete overdue result, request a corrected plan or end an unproductive attempt honestly. Don't wait for the failing model to volunteer that it failed. Start with [the execution-monitor experiment](execution-monitor-plan.md).

## 5. Keep speech coherent at playback

Start synthesis and a judgment together when the sentence is at risk of being stale. Compare the proposed sentence with the latest instruction, evidence, outstanding question and words actually heard. A correction during synthesis may invalidate an otherwise good sentence. Suppress obsolete speech or regenerate only the affected part. Measure added delay when checking loses the race to playback. The room simulates 350 ms of synthesis startup.

After an interruption, use Line.sounded() and the request to determine what remains. “The capital is Rome, and…” usually answers the question. “The capital is…” does not. “I found the keys under…” still owes the location. Resume just the missing information. Check repeats, dropped facts, self-interruptions and whether the person asked for silence.

## 6. Navigate according to the purpose of the trip

“Go to the kitchen” and “see whether the kitchen door is open” have different success conditions. A blocked route might still permit the observation. Arrival alone might prove nothing. Decide whether another viewpoint, a changed approach, a question or an honest partial result is useful. During a search, an early sighting might justify stopping to inspect.

Keep drive control, stop, obstacle handling and localization in the existing systems. Evaluate the value of the trip above them. Compare redundant travel, retries, wrong destinations and actual answers.

## 7. Know when to stop looking for a speaker

In src/voice3/gaze.py the controller uses microphone bearings, face detections, height guesses and periodic retries. Keep that loop local. At acquisition failures, consider how often the same area has been searched, whether the bearing is stable, whether someone is addressing Bloop and what camera work a renewed search would disrupt.

Choose to maintain orientation, try a different height, resume the task, or stop searching until new evidence such as a changed bearing arrives. A temporary glance can be enough. Measure fruitless sweeps, disrupted observations and missed reacquisitions. The current room's eye-command logs cannot establish this. Replay bearing, pose and detection histories or build a focused simulation first.

## 8. Check completion independently

For “behind, right, left, kitchen, one report”, ask separately whether the required views were obtained in order, whether findings correspond to the right places and whether the requested report was actually heard. Amend the requirements when the person changes the task. Prefer direct evidence from the camera pose and navigation results. Use semantic evaluation for questions like whether a partial finding satisfies what was asked.

If one view is missing, obtain that view. If all evidence is present, stop exploring. If only the report is missing, wake conversation without restarting physical work. Count premature finishes and unnecessary extra steps.

## 9. Recover without starting over

Separate failure of a call from failure of the job. For a temporary tool error, retry where appropriate. For missing evidence, gather it. For a wrong objective, return to the original words and edits. For repeated failure under unchanged conditions, change strategy or ask for help. If the person has moved on, retire the work. Preserve valid progress and avoid replaying completed actions.

Test with injected tool failures, stalls, wrong capability choices, partial completion and cancellation during recovery. Track the fraction of jobs actually rescued, wasted calls and new errors introduced by recovery.

## Order of investigation

Begin with independent execution monitoring. It has existing positive and negative examples and can use text alone. Next test speech checks during synthesis, then visual search and evidence selection. Keep each comparison small enough to tell which decision earned its place. Don't install all nine mechanisms in advance.
