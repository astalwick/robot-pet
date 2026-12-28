# Plan: better bearings from the mic board (2026-12-28)

The board does the direction finding. We choose which of its answers to read, and
how to turn a run of readings into one bearing for a voice.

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
4. **Count a reading only when a voice-tracking beam hears speech.** Done, not yet
   on the robot. The driver also reads the speech energy of the board's beams, and
   the tracker counts a reading only within a second of speech in a focused one.
5. **Put it on the robot and talk to it from known spots.**
6. **Look into the board's own settings**, for the bearings it gets wrong by itself:
   straight behind with nobody there, and the left coming out short.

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

## Not in this plan

- working out direction ourselves from the raw mic channels
- anything that knows where a noise is, such as ignoring the lidar's bearing
- the bearing going stale when the robot's body turns. `gaze.py` already turns
  its own target by the IMU; `inspect_speaker_direction` does not.
