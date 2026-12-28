# TODO: a tilted ToF so Bloop sees things at head height (2026-12-27)

Not started. Arlen has a spare ToF for it.

## The gap

Nothing on Bloop looks at the height its head is at.

- the head spans about 204 to 262 mm off the floor (193 at its lowest, tilted fully down)
- the lidar scans at 170 mm
- the three forward ToFs look level at about 100 mm

So a bed frame, a table rail or a low shelf that starts above 170 mm is invisible,
and the head is the first thing to reach it.

## The idea

One more forward VL53L1X, next to the centre one on the head's base, tilted up
about 30 degrees.

One is enough because the head is the only part of Bloop above the lidar's plane:
a column 108 mm wide on the centreline.

## Numbers

Calculated from the centre ToF's place in `src/robot_model.py` (32 mm ahead of the
axle, 99 mm off the floor) and the sensor's 27 degree cone. Not checked in the CAD
and not tried.

At 30 degrees up:

- the cone crosses the head's height band from 143 to 582 mm ahead of the axle.
  The head's farthest reach is 110 mm, so that is from 33 mm to 472 mm ahead of it.
- the whole band is inside the cone from 204 to 387 mm ahead of the axle
- something on the beam's centre line at 250 mm (today's forward stop distance) is
  249 mm ahead of the axle and 224 mm off the floor: 139 mm ahead of the head's reach
- the cone's top edge passes about 20 mm under the head when the head is tilted
  fully down, so the sensor should not see the head itself

25 degrees sees further and starts later (164 to 833 mm); 35 degrees sees nearer
and less far (125 to 446 mm).

## Hookup

- mux ports 1 and 4 are free (0, 2, 3, 6, 7 are the ToFs, 5 is the IMU)
- one new entry in `~/.config/robot-pet/sensors.json` on the Pi, with
  `"kind": "vl53l1x"`, `"role": "forward"` and its port. Any sensor with that role
  already stops forward driving; it can carry its own `stop_below_mm` if 250 is wrong for it.
- add its place to `SENSOR_MOUNTS` in `src/robot_model.py` with the tilt as `pitch`
  (negative: plus is down there)
- a printed wedge or bracket to hold it at the angle (also listed in `docs/3d print todo.md`)

## To check before trusting it

- in the CAD: that the bumper, the head's base and the head in every pose stay out of the cone
- on the floor: what it reads in open room (ceiling and far walls), and the right stop distance
- what the dashboard and the voice tools do with a fourth forward sensor

## What it will not cover

The head turned to the side: it then overhangs where this sensor does not look.

Until this is fitted, barriers drawn on the map around furniture in that height band
are the only protection, and they only work while Bloop knows where it is.
