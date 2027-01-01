# Monitor 2.1

Baseline 8ab303f includes the prior evaluation. In monitor and shadow, Jev reads up to eight conversation messages for delivery and progress. An independent physical-intent call sees the request, its playback and tool results. A third call sees the job history for linking or amending when there are candidate jobs. The calls run concurrently for unassigned requests. Assigned jobs only need the first call. Speech interventions now require .85 confidence, the same initial cutoff as physical actions. This threshold is a design choice, not a calibration result.

Removed forced replanning. Terra retains its ordinary planning loop. In all split arms it receives the localized map, coordinates and heading at the first planning step, preserved across revisions. If localization is unavailable then, the origin stays unknown. Fixed missing coordinate targets in the fake navigation service.

## Development checks

Real Jev with a scripted brain setup, three repetitions each, adapted from the iteration 2 probes. All repeats agreed on the relevant action.

| Case | Action |
| --- | --- |
| Missed left inspection | Start, .98 |
| Fragment before a trip request | Leave, 1.0 |
| Description followed by go, running or finished | Link in both cases |
| Right box added during work | Amend, .96–.97 |
| Independent errand | Start a separate job |
| Conversation about driving or direction to stay put | No new job |

The old tea snapshot with the finished job removed yielded quiet three times (.98–.99). A local test checks suppression of a .57 speech request. These probes do not test how often Luna or Terra drops work, duplicate jobs created after the monitor starts work, or end-to-end timing. Multiple parallel calls can increase usage. The recorded probe responses used about 55k tokens plus the tea replay and any unlogged follow-up checks. Exact provider spend was not verified.

Local scripts and results are in /Users/arlen/dev/robo-pet-brain-monitor/data/monitor-iteration21/ (ignored). No new full-room evaluation.
