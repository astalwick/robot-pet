# Gamepad Teleop

Boot-ready gamepad teleop runs as `gamepad-teleop.service` (`src/ros_nodes/gamepad_teleop_node.py`). It waits for a PS5 or Xbox 360 controller, then publishes `geometry_msgs/Twist` on `/cmd_vel_teleop` while RB (R1 on the PS5 controller) is held. `robot-twist-mux.service` forwards that to `/cmd_vel`; `robot-motion.service` owns the RoboClaw and applies safety gating from range sensors.

## Safety Checklist

- Put the wheels up for first tests after any wiring, RoboClaw config, or sign-convention change.
- Start with the default `--speed-scale 0.25`.
- Keep RB released until you are ready for motion.
- Confirm the RoboClaw is powered and `ReadVersion` works.
- Release RB, turn off the controller, or stop the service to command zero speed.

## Pairing a PS5 controller

Hold PS and a face button (triangle, circle, X or square) for over 5 seconds until the lights flash twice. Each face button remembers one device. Then on the Pi:

```bash
bluetoothctl
scan on                # wait for "DualSense Wireless Controller"
pair AA:BB:CC:DD:EE:FF
trust AA:BB:CC:DD:EE:FF
connect AA:BB:CC:DD:EE:FF
```

After that, pressing PS reconnects it. If it last used another device, hold PS and the robot's face button for about 3 seconds.

Linux can take many seconds to notice a lost Bluetooth link, so the driver watches the controller's motion sensors, which report constantly. Half a second of silence stops the robot. To drive again, release RB and press it again once the controller reconnects.

## Diagnostics

Diagnostics are hardware bring-up scripts, not the normal driving path. Run them from the repo root with the venv active:

```bash
source .venv/bin/activate
python scripts/diagnostics/controller-test.py
python scripts/diagnostics/controller-state.py
python scripts/diagnostics/roboclaw-read-version.py
python scripts/diagnostics/controller-roboclaw-speed-test.py --speed-scale 0.15
```

`controller-roboclaw-speed-test.py` is the hardware-proven source of truth for gamepad signs and wheel targets.

## Service

Install and enable services with:

```bash
./setup.sh
```

Inspect the gamepad service with:

```bash
sudo systemctl status gamepad-teleop
journalctl -u gamepad-teleop -f
```

The service publishes dashboard telemetry to `robot-telemetry.service` at 5 Hz, including the active drive tuning. Telemetry is best-effort; if the hub is stopped or restarting, driving continues.

Restart it after changing code:

```bash
sudo systemctl restart gamepad-teleop
```

Voice motion tools (`wiggle`, `move_forward`) use `/run/robot-pet/motion-intent.sock` on `robot-motion.service`. If voice reports `motion_socket_missing`, check `journalctl -u robot-motion` for `motion intent socket at` or `motion intent bridge unavailable`. Restarting `robot-motion` recreates the socket.

Gamepad wheel commands are published as `geometry_msgs/Twist` on `/cmd_vel_teleop`; `robot-twist-mux.service` forwards them to `/cmd_vel` for `robot-motion`. Check the path with `ros2 topic hz /cmd_vel_teleop` and `ros2 topic hz /cmd_vel`.

## Foreground Debugging

Stop the service before running the node in the foreground so only one process owns the controller:

```bash
sudo systemctl stop gamepad-teleop
cd ~/robot-pet
PYTHONPATH=src scripts/ros-node.sh src/ros_nodes/gamepad_teleop_node.py --speed-scale 0.15
```

Useful flags:

- `--config /home/pi/.config/robot-pet/drive_tuning.json`
- `--device /dev/input/eventX`
- `--qpps 2425`
- `--speed-scale 0.25`
- `--turbo-scale 0.75`
- `--turn-scale 1.0`
- `--left-stick-deadzone 0.15`
- `--right-stick-deadzone 0.15`

Acceleration shaping (slew) is owned by `robot-motion`, which reads the `qpps_slew_limit` from the shared drive tuning config; the gamepad sends raw targets and has no slew flag.

Drive tuning defaults are loaded from `/home/pi/.config/robot-pet/drive_tuning.json` when present. The dashboard writes this file and restarts `gamepad-teleop.service` and `robot-motion.service` to apply changes.

## Controls

- Left stick Y: forward/back. Forward is `-ABS_Y`.
- RB (R1): deadman. The wheels stay still unless RB is held. The head moves without it.
- LB (L1): turbo mode while held.
- Left and right trigger (L2, R2): roll the head to its left and right.
- Create (Back): bring the head back to center. A tap is enough, and moving the head takes over.

"Two-stick driving" in the web dashboard's drive config picks what the rest does:

| | Off (the default) | On |
|---|---|---|
| Turn | left stick X | right stick X |
| Pan and tilt the head | right stick | D-pad |

With one stick, steering builds gently from the deadzone, so a slightly crooked push still drives straight.

The face buttons change Bloop's eyes. A tap shows a random expression from the button's group, never the same one twice in a row, and it stays until the next. Holding the button for a quarter of a second plays a reaction instead.

| Button | Tap | Hold |
|---|---|---|
| Cross (A) | happy, excited, laughing, loving, playful or proud | yes |
| Circle (B) | angry, annoyed, suspicious or bored | no |
| Triangle (Y) | curious, listening, thinking, confused or surprised | celebrate |
| Square (X) | sad, scared, embarrassed, pleading or sleepy | dizzy |

Options (Start) goes back to neutral.

The groups are in `src/control/expression_buttons.py`.

## Head

`robot-head` owns the head's three SC09 servos, and the gamepad steers them through it: see [head.md](head.md). A joint starts moving when its stick or trigger passes halfway, at 60 degrees a second, and when you let go it stops about 3 degrees further on and stays there. It stops by itself at pan 120 degrees each way, roll 25 degrees each way, and tilt 65 up or 40 down. A joint is limp after power-on until it is first moved.

The servos have power while the controller is in use and for a minute after, see Power below. The voice holding the head in a pose keeps them powered too.

## Power

A controller that is only connected powers nothing. The motor rail and the lidar come on when the controller is in use: you hold RB, drive, steer the head or press an expression button. Just moving a PS5 controller counts too, so picking it up wakes the robot before the first push of a stick. Its motion sensors decide that: it is moving when its turning speed changes by more than 2 degrees a second within a second (lying still it changes by 0.3; `scripts/diagnostics/controller-motion.py` shows the live numbers).

The rail and the lidar stay on for a minute after the controller was last in use. The wheels answer about a second after a cold wake, and the lidar's scans arrive 2 to 3 seconds after that. Until they do, driving is gated by the ToF sensors alone, as if the lidar were unplugged.

`gamepad-teleop` reports this as `in_use` in its `gamepad` hub message, and `robot-battery` switches the rail from it.

A PS5 controller never turns itself off while it is connected, so after 10 minutes without use `gamepad-teleop` drops its Bluetooth link (`bluetoothctl disconnect`), which turns it off. Press PS to bring it back. This only saves the controller's battery. To turn it off by hand, hold PS for about 10 seconds. The Xbox controller turns itself off.

The mixer matches the working speed diagnostic:

```text
left = clamp(forward + turn, -1.0, 1.0)
right = clamp(forward - turn, -1.0, 1.0)
M1 = left
M2 = right
positive left and right QPPS = robot-forward
```

## Kinematics

The mixer produces wheel QPPS; `control/differential_drive.py` converts that to a body twist for `/cmd_vel_teleop` and back again in `robot-motion`. Positive `angular_z` is a left (counter-clockwise) turn.
