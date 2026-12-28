# Plan: better bearings from the mic board (2026-12-28)

The board says whether someone is speaking. The angle is worked out by us, from
the board's four raw microphones, and a run of angles is voted into one bearing
for a voice.

Steps 1 to 5 kept the board's own angle and chose which of its readings to count.
That was not enough: the board put a voice from the left straight behind. Steps 7
to 11 replace its angle with ours.

## What was wrong

- `follow_voice` (`src/robot_voice2.py`) reads the board's `DOA_VALUE` every 0.1 s:
  one angle and one "speech detected" flag.
- `DoATracker` (`src/voice/doa.py`) took an angle only after readings stayed within
  5 degrees of the first one for an unbroken 0.5 s.

That rule fails where a bearing matters most. "Hey Bloop" lasts about 0.7 s, and
the board takes about half a second to swing to a new direction (2026-06 notes:
`27, 121, 161, 174, 178, 180`). So the wake word often gave no bearing, and the
tracker went on serving whatever older angle it had.

The flag is all the speech detection there is. Which beam `DOA_VALUE` comes from,
and what the flag counts as speech, are not documented.

## The plan

1. **Vote instead of waiting for a still run.** Done, in `src/voice/doa.py`. The
   tracker keeps the last 1.5 s of readings that had speech. The bearing is the
   reading that most of the others lie within 10 degrees of, once three back it
   and they are more than half. Readings from while the beam swings over scatter
   and lose. A gap in the speech no longer throws away what was heard.
2. **Log what else the board knows.** Done:
   `scripts/diagnostics/respeaker-direction-log.py`.
3. **Run the log at the robot.** Done once, 2026-12-28: four minutes, with a voice
   from the front and then from the left. What it showed is below.
4. **Count a reading only when a voice-tracking beam hears speech.** Done. The
   driver also reads the speech energy of the board's beams, and
   the tracker counts a reading only within a second of speech in a focused one.
5. **Put it on the robot and talk to it from known spots.** Done, 2026-12-28. The
   counting test was no better, and "Hey Bloop" from 45 degrees to the left turned
   the head to look behind.
6. **Look into the board's own settings and firmware.** Done. No setting for
   direction finding is documented. Firmware 1.0.5 is out (the robot has 1.0.0),
   and its changes are about USB, channel routing and output levels, with nothing
   on direction. Not flashed.
7. **Record the four raw microphones.** Done, 2026-12-28: two minutes, a voice
   from one spot about 45 degrees to the left, five times. What it showed is below.
8. **Work out the angle from the raw microphones.** Done, in
   `src/voice2/bearing.py`. Its top comment says how.
9. **The driver keeps the newest quarter second of the raw microphones.** Done:
   `ReSpeakerAudio.raw_mics`.
10. **`follow_voice` takes its angle from them.** Done. The board's two speech
    flags still decide whether a reading counts, and so does the vote of step 1.
    A reading with nothing standing out from the room does not count. Each new
    bearing is logged beside the board's own angle.
11. **Put it on the robot and talk to it from known spots.** The same counting
    test, from the front and then the left, and a "Hey Bloop" conversation.

Who asks for a bearing, and when, stays as it is. `voice2/gaze.py` takes one only
when Scribe heard words within two seconds of it, or the wake word was just said.
`inspect_speaker_direction` gives the newest one and its age.

## What the board has besides `DOA_VALUE`

From the vendored `scripts/diagnostics/respeaker-flex-python-control/xvf_host.py`:

| Register | What it gives |
| --- | --- |
| `AEC_AZIMUTH_VALUES` | Four angles: two slow focused beams that lock onto a speaker, the free-running beam that scans the room, and the auto-selected one. |
| `AEC_SPENERGY_VALUES` | Speech energy for each of the four beams. Above 0 means speech; higher is louder or closer. |
| `AUDIO_MGR_SELECTED_AZIMUTHS` | First, a bearing that picks between the focused beams by speech energy, and is NaN when neither has speech. Second, the auto-selected beam's. |

XMOS built the first value of `AUDIO_MGR_SELECTED_AZIMUTHS` to say where a speaker
is. The free-running beam is the one that picks up other sound.

## What the first log showed

Firmware 1.0.0. All three registers answer, in the same angles as `DOA_VALUE`, so
nothing has to be converted. `DOA_VALUE` follows whichever focused beam the board
picked, a few readings behind, and passes through angles in between on the way.

Replayed through the tracker, about a minute of one voice from two spots gave:

| Seconds | Bearing from front | Where that is |
| --- | --- | --- |
| 17-18 | +9 | front |
| 20-42 | +148 | behind, to the left |
| 43-44 | +61 | front-left |
| 52-60 | -179 | straight behind |
| 61-66 | +59 | front-left |
| 67-70 | +75 | left |

- **Behind-left is a stale angle.** For those 20 seconds the board said "speech"
  and `DOA_VALUE` stayed at 58, where it was before the run. Neither focused beam
  had any speech energy; only the free-running beam did, at other angles. 54 of
  the 185 readings flagged as speech were this. The old rule took them as well.
- **Straight behind is the board being wrong.** A focused beam sat at 90 with
  strong speech energy, and every register agreed. With nobody talking the
  free-running beam rests at about 92 to 110, so something behind makes a steady
  sound.
- **The board's own speaker bearing is no better.** On this firmware it is given
  whenever the flag is on, stale angle and all.
- **Left came out 15 to 30 degrees short**, at +59 to +75.

Nobody was behind the robot, and the lidar was off for the whole run (the robot's
log has it turned off 40 minutes before).

Replayed with step 4 in, the 20 seconds of behind-left shrink to two (18.7 to
20.5 s). The 8 seconds of straight behind stay.

## What the raw microphones showed

- **The quiet room has no direction.** Its sound reaches the four microphones
  from everywhere at once. Asked where it comes from, the sums give a weak
  "behind", at about +160 to +170, which is where the board kept looking.
- **A voice fills only some frequencies.** In the others the room is all there
  is. Counting every frequency the same, the answer flipped to "behind" between
  words and at the ends of them. Counting only the frequencies ten times louder
  than the room, it stays on the voice.
- **One quarter second is not enough.** Alone, about two in three were within 10
  degrees of the voice. With what the last half second said added in, 19 in 20.
- **Height.** Each direction is tried at five heights, from level to 60 degrees
  up. That helps the angle a little. The height that fits best cannot be read as
  how high the voice is: echoes off the room shrink the gaps between the
  microphones in the same way height does, and the steepest height fits best
  whatever was said.

Replayed through the bearing and the vote, the five times gave these bearings,
beside what the board's own angle gave from the same two minutes:

| Time said | Ours | The board's |
| --- | --- | --- |
| 1 | +50 | -1, left over from before |
| 2 | +46 to +50 | -167 |
| 3 | +46 to +50 | +56 to +59 |
| 4 | +50 | +55 to +56 |
| 5 | +50 to +58 | +55 to +56 |

On the Pi a reading takes 0.3 ms when the room is quiet and 12 ms when every
frequency is loud, about eight times a second.

Not known yet: other spots, above all the front, where the robot's body is
between the voice and the microphones; a voice that moves; two voices at once.

## Not in this plan

- telling two people apart, by where they are or by their voices
- anything that knows where a noise is, such as ignoring the lidar's bearing
- the bearing going stale when the robot's body turns. `gaze.py` already turns
  its own target by the IMU; `inspect_speaker_direction` does not.
