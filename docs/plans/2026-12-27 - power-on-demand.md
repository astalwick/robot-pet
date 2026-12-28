# Power on demand: the rail and the lidar wake when something needs them

Goal: Bloop uses the least power it can while idle, and still does everything
it does today. Nothing is on because a controller happens to be connected.

## Why now

- The Xbox controller switched itself off when idle, so the rail and the lidar
  went off with it. The PS5 controller stays connected, so they stay on.
- A head look or expression asks for the rail. The motor board then answers,
  and the lidar follows the motor board, so a nod spins the lidar for a minute.
  (Read from the code; not yet watched on the robot.)
- The rail flickers. On 2026-12-27 the log shows it going off and back on
  within 0.2–1.4 s about 15 times, as `idle_no_gamepad` then
  `gamepad_connected`, with the controller connected throughout. Probably the
  gamepad's hub message going stale for a moment. Not confirmed.

## Measured on 2026-12-27 (robot logs) and 2026-12-28 (live)

| Step | Time | Note |
|---|---|---|
| Rail on → motor board answers | 0.3–1.1 s | Mostly robot-motion's 1 s retry (`retry_interval`) |
| Board answers → lidar told to start | 0.5–0.9 s | robot-lidar-status's 0.5 s timer |
| Lidar started → scans arriving | 2–3 s | Inferred from when Nav2 resumes |
| Voice move asked → rail on, from cold | 3.1 s | One sample. See phase 3 |
| Rail on → head servos answer | not measured | `robot_head.py` allows 3 s. It now logs the wait |
| Lidar on, from the Pi battery | +2.6 W | 7.8 W off, 10.4 W on, 7.7 W off again. A third more |
| Controller lying still | turn 0.31 deg/s, jolt 0.003 g | 20 s. At most 0.37 and 0.004 |
| Controller's gyro at rest | reads 1.5 deg/s | So "moving" is judged by change, not by the reading |

## The rule

Two things can be awake, and each has its own reasons.

| Asked for by | Rail (motor board, head servos) | Lidar |
|---|---|---|
| Controller in use | yes | yes |
| Voice move | yes | yes |
| Nav trip | yes | yes |
| Head look or expression | yes | no |
| Controller only connected | no | no |

- **In use** means the controller asks the robot for something (driving,
  steering the head, an expression button), RB is held, or (PS5) the controller
  itself is moving: it has been picked up or is in someone's hands. The Xbox
  controller has no motion sensors, so for it holding RB is the wake.
- **The linger is 60 s.** Rail and lidar stay on for 60 s after the last
  reason in the first three rows. Holding the controller keeps resetting it.
- The head keeps its own 60 s pose hold, as now. It holds the rail, never the
  lidar.

## Who decides

`robot-battery` already owns the rail. It gains one flag, `wheels_wanted`, in
its `motor_rail` hub message: true while a controller is in use, a voice move
or a nav trip asks, and for 60 s after.

- Rail on = `wheels_wanted`, or the head asks. Low-battery cutoff still wins.
- Lidar on = `wheels_wanted` and the motor board answers.
  `robot-lidar-status` reads the flag where it reads `roboclaw_ready` today.
  The board check stays, so the wall switch being off still keeps the lidar
  still.

One clock, in one service. The 3 s debounce in `robot-lidar-status` and the
dashboard's manual lidar button stay as they are.

## Phases

### Phase 1 - Measure

Nothing changes in how the robot behaves.

- Done: `scripts/diagnostics/controller-motion.py` prints, each second, how
  much the controller's turning speed and the pull on it changed. Lying still
  is in the table above.
- Done: the lidar's draw, in the table above.
- Written, not yet on the robot: `Head.wake` logs how long the servos took to
  answer when they had to be powered first.
- Decided: the controller is moving when its turning speed changes by more
  than 2 deg/s within a second. That is six times what it reads lying still.
  A hand only has to cross it once a minute to keep things on. Phase 2's
  "hold it for two minutes" check is the test.
- Later: the head's wake time. Once phase 2 is on the robot the rail is off
  when idle, so any nod writes the line.
- Dropped: the LiPo's draw with the rail on and idle. The motor board reports
  motor current only, so it needs a meter in the line.
- Dropped: a sofa reading. A wake from sitting down beside the controller is
  fine.

### Phase 2 - Rail and lidar follow demand

Built 2026-12-28, not yet on the robot.

- `drivers/controller.py`: keep the motion readings instead of throwing them
  away, and say whether the controller is moving (the 2 deg/s rule from
  phase 1).
- `gamepad_teleop.py`: publish `in_use` in the gamepad message, at once when it
  changes and every 0.5 s as now. It stays true for 2 s after the last input.
- `robot_battery.py`: `gamepad_connected` is no longer a reason; `in_use` is.
  `motion_power_hold_seconds` goes from 5 to 60. Publish `wheels_wanted`. The
  head keeps a 5 s hold of its own, so a hub hiccup doesn't cut the servos.
- `lidar_status_node.py`: follow `wheels_wanted` and the board, not the board
  alone.

Gamepad head steering needs no change: moving a stick is "in use", so the
rail comes on.

Arlen verifies:
- Controller on the table: after 60 s the rail and lidar go off. Pick it up:
  both come on before a stick is touched.
- Hold it without touching anything for two minutes: both stay on.
- Voice "nod" from idle: the head moves and the lidar stays still.
- The rail no longer flickers in the log over an evening.

### Phase 3 - Wake faster

Built 2026-12-28, not yet on the robot.

- `robot_motion.py` tries the motor board before it has asked for the rail,
  and cannot publish while it is trying. A failed try blocks about 2 s, then
  sleeps 1 s. That matches the 3.1 s sample. Seen live on 2026-12-28 with the
  board unpowered: a try every 3.0 s, and the hub called robot-motion stale in
  28 of 40 snapshots. So: publish the request before trying, and don't try
  while the rail is off.
- After the rail comes on, a failed try is tried again at once for the first
  3 s, not after 1 s, and only after that is the board called silent (the wall
  switch).
- `robot-lidar-status` acts when the hub message arrives, not on its 0.5 s
  timer.
- `robot-motion` logs `RoboClaw ready after N s of trying`. A try made while
  the board is still booting blocks for up to a second (the motor board
  library's fixed serial timeout). If the log shows about a second every time,
  a short wait before the first try would be quicker.

Target, from idle: wheels answer the stick within 0.5 s, scans within 3 s.

Arlen verifies: from idle, a stick push drives almost at once. With the pick-up
wake it should already be awake.

### Phase 4 - A voice move waits for the lidar

Built 2026-12-28, not yet on the robot.

Only voice moves wait. A controller move never does: until scans arrive it is
gated as if the lidar were unplugged, as today.

- A voice move that drives forward or back does not start until scans are
  arriving. A turn in place starts at once: the safety gate never blocks turns.
- The wait shares the existing 8 s limit (`intent_wait_timeout`). Past it the
  move fails as `lidar_unavailable`, and the voice is told why.
- With the lidar unplugged there is no wait, and the move runs as today.
  `robot-motion` reads "plugged in" from the hub's `lidar` message, so there is
  no wait either while `robot-lidar-status` is not running.
- The wait happens before the move starts. A move the gate blocks midway fails
  as `safety_blocked`, so the gate is the wrong place for it.

Nav trips already wait for the lidar. No change.

Arlen verifies: "come forward a bit" from idle starts about 3 s later, with
the lidar spinning. "Face me" turns at once. Lidar unplugged: both still work.

### Phase 5 - The controller sleeps

Built 2026-12-28, not yet on the robot. `bluetoothctl disconnect` has not been
tried on the controller: it was off. `gamepad-teleop` runs as `pi`, which may
talk to bluetoothd. If the light stays on after the link drops, this phase
needs another way.

- After 10 minutes not in use, `gamepad_teleop.py` disconnects the PS5
  controller (`bluetoothctl disconnect`). The PS button brings it back.
- This only saves the controller's battery. Robot power no longer depends on it.

Arlen verifies: the controller's light goes out after 10 minutes on the table,
and one press of the PS button reconnects it.

## What we give up

- **Gamepad, first seconds after idle.** If the robot was asleep and the
  pick-up wake didn't fire, driving starts before the lidar scans. The ToFs
  still cover cliffs and low things ahead. Reversing has no cover for up to
  3 s. Accepted: a person is driving.
- **Voice, first straight move after idle.** About 3 s of waiting.
- **Voice, with the lidar switched off by hand.** The dashboard button holds
  until the wheels are next wanted afresh. Until then a voice move forward or
  back is refused as `lidar_unavailable`. Turns still work.
- **A controller that moves wakes Bloop,** whoever moved it: sitting down
  beside it on the sofa, or carrying it in a bag. Accepted. It costs a minute
  of rail and lidar each time.

## Not doing

- **Lidar on at the wake word.** It would remove the voice wait, but the lidar
  would spin through every conversation. Come back to it if 3 s feels slow.
- **Starting the lidar before the board answers.** Once phase 3 lands the board
  answers in about 0.3 s, so there is little to gain, and the wall-switch check
  would need a second path.
- **Blocking gamepad driving until the lidar is up.**

## Also touched

- Docs: `ARCHITECTURE.md` (rail and lidar paragraphs), `gamepad-teleop.md`,
  `head.md`, the lidar help text on the dashboard ("The lidar follows the motor
  rail").
- Tests: `test_robot_battery.py`, `test_gamepad_teleop.py`,
  `test_controller.py`, `test_robot_motion.py`, and a first test for the lidar
  follow rule.
