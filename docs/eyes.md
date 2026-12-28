# Using Bloop's eyes

`robot-eyes` owns the eyes' USB port. Any program on the robot can ask it for an expression.

From a shell on the robot:

    ~/robot-pet/scripts/eyes happy

From the Mac:

    ssh pi@robot-pi.local robot-pet/scripts/eyes happy

From Python:

```python
from telemetry.paths import DEFAULT_EYES_SOCKET
from telemetry.socket_client import publish_message, send_voice_command

send_voice_command(DEFAULT_EYES_SOCKET, {"cmd": "happy"})  # waits for the reply
publish_message(DEFAULT_EYES_SOCKET, {"cmd": "happy"})     # doesn't wait, for a control loop
```

To try everything by hand, run `make robot` in `firmware/eyes`. It opens the Mac viewer, and the robot follows along.

## Expressions

An expression stays until the next one, unless it comes with a number of seconds: `{"cmd": "happy", "for_seconds": 20}`
is happy for 20 seconds and then `neutral`, give or take a second. Each has its own way of blinking, glancing and fidgeting, so there is no need
to send it again.

| Command       | Use it when Bloop                              |
|---------------|------------------------------------------------|
| `neutral`     | has nothing particular going on                |
| `happy`       | is pleased, or greets someone                  |
| `excited`     | can't wait                                     |
| `laughing`    | hears or tells a joke                          |
| `loving`      | is shown affection                             |
| `playful`     | teases, or plays a game                        |
| `curious`     | notices something new                          |
| `listening`   | hears someone speak                            |
| `thinking`    | is working out an answer                       |
| `confused`    | didn't understand                              |
| `surprised`   | didn't expect that                             |
| `scared`      | is picked up, or close to an edge              |
| `sad`         | gets bad news, or fails                        |
| `angry`       | is cross                                       |
| `annoyed`     | is blocked, or asked the same thing again      |
| `suspicious`  | doubts it                                      |
| `sleepy`      | is low on battery, or up late                  |
| `embarrassed` | made a mistake                                 |
| `pleading`    | wants something, such as its charger           |
| `proud`       | did something well                             |
| `bored`       | has had nothing to do for a while              |

## Reactions

A reaction plays once, then the expression carries on. A new reaction replaces one that is still playing.

| Command     | What it does                          | Lasts |
|-------------|---------------------------------------|-------|
| `yes`       | nods                                  | 1.2 s |
| `no`        | shakes its head                       | 1.3 s |
| `celebrate` | loops around and hops for joy         | 3.3 s |
| `dizzy`     | eyes turn to spirals, then blinks it off | 3.6 s |

## Everything else

| Command         | What it does                                                                               |
|-----------------|--------------------------------------------------------------------------------------------|
| `talking on`    | the eyes pulse as if speaking, on top of any expression, until `talking off`               |
| `talking off`   | stops that                                                                                 |
| `look 0.5 -0.2` | looks somewhere: x from -1 to 1 (right on the screen), y from -1 to 1 (down). `look 0 0` is straight ahead |
| `sleep`         | dozes off and switches the screens off                                                     |
| `wake`          | wakes up. An expression sent during sleep shows now                                        |
| `status`        | changes nothing, just replies                                                              |

## Replies

Send one line of JSON to `/run/robot-pet/eyes.sock` and get one back, then the connection closes.

    {"cmd": "happy"}
    {"ok": true, "expression": "happy", "talking": false, "awake": true}

If something is wrong, `ok` is false and `error` says why:

| Error                | Meaning                                                                     |
|----------------------|-----------------------------------------------------------------------------|
| `unknown command`    | check the spelling, or update the eyes with `make flash-robot`              |
| `eyes not connected` | the ESP32 is unplugged or not answering. The service keeps trying           |

`send_voice_command` returns `None` if the service isn't running, or is too slow to answer.

## Good to know

- The last command wins. The service has no priorities, and the only expression it picks itself is the `neutral`
  that ends one given for some seconds.
- The head can move with an expression. That is `robot-head`'s job, see [head.md](head.md): send it the same name.
- If the eyes are unplugged and come back, they get their last expression, talking and sleep back.
- Nothing sets `talking` yet. The voice should turn it on when it starts to speak and off when it stops.
- A new expression goes in `firmware/eyes/src/expressions.cpp` and in the table above, and on a
  controller button in `src/control/expression_buttons.py`. The service needs no change.
