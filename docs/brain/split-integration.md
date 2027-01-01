# Split brain integration, January 1

The robot and rehearsal share src/brain/session.py. Keep the normal robot launch arguments and environment. Add `--engine plain` to run Luna and Terra together, or `--engine monitor` to include Jev (requires JEV_API_KEY). Omit the flag to return to Voice3. No service configuration was changed.

Luna and Jev submit work through the same checks. Reusing a request returns its job. A second errand during active work needs an explicit queue decision naming the active job. Distinct requests with similar wording can still be mistaken for separate errands.

In split sessions a timer note is the actual spoken line. Terra can also supply a cue when it begins a timed wait. Both bypass another reasoning turn and can interrupt robot speech. Human speech can delay playback. Completed work gets the next sentence boundary ahead of ordinary queued talk.

## Simulator evidence

See timeline.txt under data/voice2-rehearsal/brain-monitor/ in each of these local runs.

- 20270101-143835-monitor-short-2 and 20270101-143835-monitor-short-6. Three glue cues began 0.36–0.41 seconds after their deadlines, measured from timer creation.
- 20270101-143835-monitor-long-1. The full hunt exposed late and repeated pose announcements. This preceded the direct wait cue and request tracking fixes.
- 20270101-144403-monitor-pose. Replayed only the last stop. The hold began at 61.75 seconds. The cue was due at 81.75 and played once at 83.77 when the transcript committed. Bloop also gave two versions of a rhyme. The subsequent prompt change distinguishes queued speech from missing answers. It has local test coverage but has not been rehearsed again.

For a first supervised robot check, ask a question during a timed hold, then describe one short round trip and say “Okay, go.” Listen for one cue and one answer, and verify a single departure and return. No hardware results yet.
