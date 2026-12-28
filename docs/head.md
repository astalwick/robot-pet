# Using Bloop's head

`robot-head` owns the head's three servos: pan, roll and tilt. The gamepad steers them through it, and any other
program on the robot can ask it to look somewhere or to move with an expression.

From Python:

```python
from telemetry.paths import DEFAULT_HEAD_SOCKET
from telemetry.socket_client import publish_message, send_voice_command

send_voice_command(DEFAULT_HEAD_SOCKET, {"look": [30, -10]}, timeout=5)  # waits for the reply
publish_message(DEFAULT_HEAD_SOCKET, {"cmd": "curious"})                 # doesn't wait
```

Send one line of JSON to `/run/robot-pet/head.sock` and get one back, then the connection closes.

## Looking

    {"look": [30, -10]}
    {"ok": true, "left": 30, "up": -10, "roll": 0, "seconds": 0.6}

The two numbers are degrees from straight ahead and level: left is positive, as it is for the wheels' `turn`, and up
is positive. The reply comes at once. `left` and `up` are where the head is going, which is no further than a joint's
limit: 120 degrees to either side, 65 up and 40 down. `seconds` is how long it still needs to get there, at
60 degrees a second, so wait that long before taking a picture.

A third number rolls the head: `{"look": [0, 0, 15]}` tips it 15 degrees toward its left shoulder, and it goes as far
as 25 either way. Without one, a look puts the roll back to level. A look to where the head already points moves
nothing and needs no power.

## Expressions

    {"cmd": "curious"}
    {"ok": true}

The names are the eyes' own, from [eyes.md](eyes.md). Send the same name to both and the face and the head agree.
The head moves for these, from wherever it last looked:

| Expression                         | What the head does                      | By how much      |
|------------------------------------|-----------------------------------------|------------------|
| `yes`                              | nods twice                              | 10 to 16 degrees |
| `no`                               | shakes once, starting on either side    | 15 to 25 degrees |
| `curious`, `confused`              | cocks to one side or the other          | 10 to 18 degrees |
| `sad`, `sleepy`                    | hangs                                   | 12 to 20 degrees |
| `embarrassed`                      | hangs a little                          | 8 to 15 degrees  |
| `bored`                            | hangs a little                          | 8 to 14 degrees  |
| `proud`, `surprised`               | lifts                                   | 8 to 15 degrees  |
| `excited`                          | lifts a little                          | 6 to 12 degrees  |

The amount is picked afresh each time, and so is the side, so no two are quite alike. For any other name the head
goes level, still looking where it last looked. If it is level already, nothing moves and no power is asked for.

The table is `HEAD_MOVES` in `src/robot_head.py`. The numbers are first guesses: change them there.

## The gamepad

    {"steer": [1, 0, 0]}

This is what `HeadDriver.steer` takes: a direction for pan, roll and tilt, each 1, -1, 0 to stop or `"center"`.
The gamepad sends it again and again while a stick is held, and once more when it is let go. If nothing comes for
half a second while a joint is moving, the joint stops, so a crashed gamepad can't leave the head running to its limit.

The gamepad always wins. While it steers, a look or an expression is refused, and one under way is dropped.
Afterwards the head stays where the gamepad left it, and the next expression leans from there.

## Power

The servos run off the motor rail, which is off most of the time. So a look or an expression first asks
`robot-battery` for the rail, by reporting `power_requested` to the telemetry hub as the source `head`, and waits
up to three seconds for the servos to answer. That takes about a second when the rail was off. The lidar stays off:
it only spins when something wants the wheels.

The pose is held for a minute after the last look or expression. Then the head goes level and the rail is let go.
A look or an expression can say how long instead, up to ten minutes: `{"look": [30, 0], "for_seconds": 5}`.
A servo without power is limp, so the head may sag then.

A head request alone never turns the rail back on after a low-battery cutoff.

## Replies when something is wrong

| Error                               | Meaning                                                                |
|-------------------------------------|------------------------------------------------------------------------|
| `the gamepad is moving the head`    | try again once the sticks are let go                                   |
| `the head's servos aren't answering`| no power after three seconds, or the adapter is unplugged              |
| `expected a line like ...`          | the line wasn't one of the three above                                 |

`send_voice_command` returns `None` if the service isn't running, or is too slow to answer. Give it a timeout of
five seconds: the wait for power comes before the reply.

## Good to know

- The service doesn't know where the head is when it starts, or after the gamepad has moved it. It reads the servos
  the next time it has to move them.
- A joint with less than 4 degrees to go is left alone. Tiny moves make these servos stick and hop.
- Voice2's `look` tool points the head here before it takes a picture, its `move_head` tool points and rolls it
  without one, for a number of seconds if it says so, and its wheel tools straighten the head first.
  `set_expression` sends its name here and to the eyes.
- The camera is in the head. The ruler and corridor lines on a picture are drawn for a camera that looks straight
  ahead, so Voice2 leaves them off any other picture.
