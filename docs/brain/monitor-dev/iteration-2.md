# Iteration 2 — shared commitments

The simulator monitor follows the brain's numbered intentions. One intention can have several source utterances and one worker. Undelegated requests remain individually visible so the monitor can still notice missed work.

Jev sees the last eight person or robot messages, including tools and actual playback. It also sees active jobs and the last three closed jobs with their goals, source words, instructions, findings and four recent evidence entries each. The snapshot includes current body and navigation state, conversation activity, running tools and to-dos. It omits raw images, sealed reasoning and proposed tool speech. A conversation fold can leave fewer than eight messages available.

For unassigned requests Jev can link to an existing job or add an explicit missing instruction to a matching pending or working job. Both require .85 confidence. Linking retains the source words without executing them twice. An amendment preserves evidence and ongoing actions. Terra discards a proposed plan if its instructions changed while thinking, including a premature finish. A newer assignment invalidates a deferred start. Starting earlier work now requires Jev to explicitly identify a separate errand.

The two failures from the previous evaluation have scripted tests in tests/test_execution_monitor.py and tests/test_voice3_rehearsal.py. The room test confirms one job after a description followed by “Okay, go.” The worker test adds the right box while Terra is producing its final answer about the left one.

No paid calls or deployment. Real Jev selection of numbered choices, live timing and cost remain unverified. Incorrectly selecting separate work can still create a duplicate. This change does not solve stale speech already queued for playback.
