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

`null` for a number leaves that as it is: `{"look": [null, null, 15]}` only rolls the head, wherever it looks.

## Expressions

    {"cmd": "curious"}
    {"ok": true}

The names are the eyes' own, from [eyes.md](eyes.md). Send the same name to both and the face and the head agree.
The head's pose is where it looks, plus how it leans. An expression only leans it, from wherever it looks, and for
no longer than the expression's seconds. The head leans for these:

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
stops leaning, still looking where it looked. If it leans no way already, nothing moves and no power is asked for.

The table is `HEAD_MOVES` in `src/robot_head.py`. The numbers are first guesses: change them there.

## Following

    {"follow": [30, 20]}
    {"ok": true, "left": 30, "up": 20, "seconds": 0.5, "following": true}

This keeps the head looking toward a direction whenever no look has it. The two numbers are a look's: degrees left
and up. Send it again every second or so, with where to follow now. If nothing comes for five seconds the following
is over, as it is at `{"follow": null}`, and the head looks straight ahead again.

A look that names a direction wins: the head looks there for the seconds it gave, or for six seconds if it gave
none, and then goes back to what it follows. A follow that arrives meanwhile is noted and moves nothing.

    {"follow": [30, 20], "keep_look": true}

A follow that says `keep_look` has a look go on holding the head: each one keeps it for six seconds more. The voice
says it while the robot works on something it was asked to do, so the camera stays where the model pointed it
until the work is over.

Nothing else takes the head from what it follows. An expression leans it, a nod or a shake goes around it, and a
look with `null` for left and up only rolls it. If the one it follows moves meanwhile, the head goes along, still
leaning.

The reply says where the head points, or is going, and how many seconds it still needs, lean and all. So whoever
follows knows which way the camera sees, and from when. `following` is false while a look has the head or it leans:
then the camera may not show what is followed.

The rail stays on for as long as the head follows.

Voice2 follows whoever is talking, for as long as a conversation lasts: `src/voice2/gaze.py`.

## The gamepad

    {"steer": [1, 0, 0]}

This is what `HeadDriver.steer` takes: a direction for pan, roll and tilt, each 1, -1, 0 to stop or `"center"`.
The gamepad sends it again and again while a stick is held, and once more when it is let go. If nothing comes for
half a second while a joint is moving, the joint stops, so a crashed gamepad can't leave the head running to its limit.

The gamepad always wins. While it steers, a look, an expression or a follow is refused, and one under way is
dropped. Afterwards the head stays where the gamepad left it until something moves it. An expression that leans
puts it straight ahead first, and a follow takes it back.

## Power

The servos run off the motor rail, which is off most of the time. So a look or an expression first asks
`robot-battery` for the rail, by reporting `power_requested` to the telemetry hub as the source `head`, and waits
up to three seconds for the servos to answer. That takes about a second when the rail was off. A servo that has only
just woken reports a position still climbing to the true one, so the head reads them again until two readings
agree, and only then moves. The lidar stays off: it only spins when something wants the wheels.

The same report says `moving` while the servos turn. The microphones hear them from a few centimetres away, so
`robot-voice` takes no voice direction then.

A look or a lean is held for a minute. Then the head goes straight and level and the rail is let go. A look or an
expression can say how long instead, up to ten minutes: `{"look": [30, 0], "for_seconds": 5}`. A nod or a shake
is over when it has played.
A servo without power is limp, so the head may sag then.

A head request alone never turns the rail back on after a low-battery cutoff.

## Replies when something is wrong

| Error                               | Meaning                                                                |
|-------------------------------------|------------------------------------------------------------------------|
| `the gamepad is moving the head`    | try again once the sticks are let go                                   |
| `the head's servos aren't answering`| no power after three seconds, or the adapter is unplugged              |
| `expected a line like ...`          | the line wasn't one of those above                                     |

`send_voice_command` returns `None` if the service isn't running, or is too slow to answer. Give it a timeout of
five seconds: the wait for power comes before the reply.

## Good to know

- The service doesn't know where the head is when it starts, or after the gamepad has moved it. It reads the servos
  the next time it has to move them.
- A joint with less than 4 degrees to go is left alone. Tiny moves make these servos stick and hop.
- Voice2's `look` tool takes a picture wherever the head points and sends nothing here. It reads where that is
  from the head's telemetry, which is why the head reports at once when it starts a move. Its `move_head` tool
  points and rolls the head, for a number of seconds if it says so. Its wheel tools leave the head alone while the wheels move,
  and point it straight ahead for four seconds for the picture they take afterwards.
  `set_expression` sends its name here and to the eyes. In a conversation Voice2 also has the head follow whoever
  is talking, so a look holds the head only for a while.
- The camera is in the head. The ruler and corridor lines on a picture are drawn for a camera that looks straight
  ahead, so Voice2 leaves them off any other picture.
