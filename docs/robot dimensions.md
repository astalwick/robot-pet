> Sensor positions below are also given in `base_link` (REP-103: +x forward,
> +y left, +z up). The origin is the drive-axle midpoint on the ground centerline;
> the axle sits 51 mm behind the bumper front face, 24 mm behind the frame front and
> 216 mm ahead of the frame rear (measured 2026-10-26, replaces 55 and 217.5).
> Authoritative mount poses live in `src/robot_model.py`.

## INNER CHASSIS

272mm wide (silver frame, outside to outside, measured beside the wheels 2026-10-26, replaces 275)

- excluding wheels and power button
  272mm wide
- including wheels and power button
  332mm wide: 272 frame + 6 gap + 24 tyre on each side (2026-10-26); a tape across the wheels read 330, about 2 short; the power switch stays inside the wheels

240mm deep (silver frame, outside to outside, confirmed 2026-10-26)

- excludes caster, speaker and wheels
  335mm from the bumper face to the caster wheel's rearmost point, wheel swung fully back
- (caster rearmost at x = -284; 2026-10-26, replaces the earlier 330; the speaker is flush with the bumper face)

Head (2026-12-27, from its CAD model, not a ruler):
- the neck tube stands on the drive axle (x = 0), on the centreline
- looking straight ahead and level, the face is 88 ahead of the axle, 37 past the bumper face
- turned, tilted and rolled as far as its servos go (120 each way, 40 down to 65 up, 25 each way), the shell reaches 110 from the neck; that is the front of the outline navigation and the safety stop use (`FOOTPRINT_FRONT_X_METERS = 0.110`)
- the shell is 108 wide and 58 tall around the eyes' height, 233 off the floor, so level it spans about 204 to 262 off the floor

Ground clearance
15.5mm to screws
24.5mm to the platform underside (measured 2026-10-26, replaces 23)

Steel platform thickness 48.5mm

All heights "above the platform" are from the top of the silver frame. A black perforated plate 3 thick lies on top of the frame and stays inside its outline. The frame's corners are square.

Platform distance from ground: 73.0mm to the platform top (24.5 underside + 48.5 thickness; 2026-10-26, replaces 71.5)

---

bumper

- front face 27mm ahead of the frame front; the bar is 2.5mm thick, so 24.5mm from frame to inner (measured 2026-10-26)
- the bumper is bent a little, so expect a millimetre or two either way

---

Forward ToF boards: Adafruit VL53L1X 3967 (2026-12-27, on their new printed mounts; from the mounts' CAD models and Adafruit's board file, not a ruler):
- the board is 25.4 wide x 17.78 tall and 1.6 thick; the chip is 4.9 x 2.5 x 1.56, in the middle of the board, long side up and down
- every position below is the middle of the chip's top face; the laser's window is 1.5 from that middle toward the board's row of pin holes and the receiving lens 1.5 the other way
- the right board has the row of pin holes at the bottom; the left board hangs upside down, pin holes on top (photos, 2026-12-27); which way up the centre board is has not been checked
- the side boards stand on printed posts with the lower edge on a shelf 26.5 above the frame top: chip 108.4 off the floor (`z = 0.1084`), 24 in from each side of the frame (`y = ±0.112`)
- a side board's back is 62.6 behind the axle, so the chip's face is 59.4 behind it (`x = -0.0594`), 110.4 behind the bumper face
- the centre board hangs on the front of the head's base, on four rods through its holes: chip 99 off the floor (`z = 0.099`), on the centreline
- the centre board's back is 29 ahead of the axle, so the chip's face is 32.2 ahead of it (`x = +0.0322`), 18.8 behind the bumper face

Forward ToF boards before the rebuild (measured 2026-10-26), kept as history:
- side boards on round posts: chip faces at x = -61, y = ±112, about 124 off the floor
- centre board clipped to the camera post: chip face at x = +11.5, about 110 off the floor

Downward facing cliff ToF sensors (2026-12-27, from the bumper's own model `Final Bumper.stl` and Seeed's board file; they did not move in the rebuild):
Blue Seeed Grove VL53L0X boards with a white plug, 20 x 20, 9 thick including the plug; the chip is in the middle of the board, on the face away from the plug
each board is screwed behind a slanted plate on the bumper's end and the chip looks out through a 6 x 3.5 window in it; the two screws are 10 either side of the chip
the positions are the middle of the chip's top face; its two windows are 1.5 either side of that, along the line between the screws
68.5mm off the ground (`z = 0.0685`): 21 above the middle of the bumper bar, which is 47.5 up
121mm off center, left and right (`cliff_left y = +0.121`, `cliff_right y = -0.121`)
angled 35 degrees downward (`pitch = +0.611 rad`; positive pitch is nose-down in a z-up frame)
1mm ahead of the bumper face (`x = +0.052`)
left and right only; there is no center cliff sensor
the October ruler figures were x = +0.060, y = ±0.128, z = 0.067; the slanted plate's top edge is 76.4 off the floor in the model and was measured at 77
when the new front bumper is fitted they move 6 forward and 8 down

---

RPLidar A1 (2026-12-27, on its bridge over the rear channel; from the CAD model, not a ruler):
rotation centre 192mm behind the drive axle (`x = -0.192`); the lidar's own reading of the neck tube agrees (near side 186mm away, tube radius 6)
centred side to side (`y = 0`) and the 0 degree mark faces forward (`yaw = 0`); the lidar reads the neck at 2 degrees, not 0, which is not explained yet
scan plane 170mm above the floor (`z = 0.170`): 97 above the frame top, which is 73 above the floor; where the beam is inside the scanner is an estimate

RPLidar A1 before the rebuild (measured 2026-10-25), kept as history:
rotation centre 82mm behind the drive axle (`x = -0.082`), 135.5mm forward of the chassis rear (with the axle 216mm from the chassis rear, these two disagree by 1.5mm; the printed cover flexes and shifts, so this is as close as it can be measured without taking the mic off; we use 82)
centred side to side (`y = 0`, confirmed 2026-10-26)
the lidar is 55mm tall and sits on a printed stand whose top is 150mm above the floor, so its top is 205mm above the floor (checked twice); the laser sits about 9mm below the top, so the scan plane is about 196mm above the floor (`z = 0.196`) and about 123mm above the platform (2026-10-26, replaces 203)
motor and cable point to the rear, so the 0 degree mark faces forward (`yaw = 0`)
the scan plane clears the camera mast

---

## CAD MODEL MEASUREMENTS (2026-10-26)

Measured for the CAD model in `~/Documents/CAD Studio/Robot/model.py`
(mm, `base_link`: origin at the axle midpoint on the floor, +x forward, +y left, +z up).

Bumper:
- bar 272 wide, 30 to 65 off the ground, 2.5 thick, front face at x = +51 (27 ahead of the frame front)
- held by two round posts, 10 thick, centred 42.5 from each bumper end (y = +/-93.5)
- cliff ToF sensors sit on top of the bumper and reach 9 past the bumper face (x = +60)
- speaker is an oval 38 wide x 25 tall, centred on and flush with the bumper face

Wheels:
- tyre outside diameter 95.7 (measured 2026-10-26; the odometry's 100.2 is calibrated from distance travelled, not the tyre size)
- tyres 24 wide, hub does not protrude, 6 gap between each tyre and the frame (measured 2026-10-26)
- so the tyres run from y = +/-142 to +/-166, with wheel centres 308 apart

Rear caster:
- swivel wheel caster, wheel diameter 50 (measured 2026-10-26, replaces about 48)
- wheel swung fully back, bumper face to the wheel's rearmost point is about 335 (x = -284, 68 behind the platform rear)
- swivel pivot 24 behind the platform rear and centred side to side (x = -240, y = 0; measured 2026-10-26), so the wheel's axle trails about 19 behind it
- hangs from an L-shaped metal bracket on the frame's rear face: 32 wide, 2.5 thick, its flat arm on top and level with the frame top (73 off the floor, underside at 70.5); its leg reaches 40 down the rear face (bottom at 33)
- caster wheel 20 wide (measured)

Camera mast:
- round post 12 thick, centred on the chassis, its centre 24 behind the frame front, so directly above the drive axle (x = 0); top of the camera at 180 off the ground
- camera mount 28 wide x 30 tall; front to back it is the 3 swivel mount plus the 3.5 the camera sticks out, so 6.5 deep
- the post ends in a tilting swivel mount 3 thick, centred on the post; the camera sticks out 3.5 past it, so with the camera level the lens tip is 5 ahead of the post centre (x = +5)
- the camera tilts, so the cover needs room for it to swing
- the centre forward ToF board is clipped to the same post below the camera, 1.5 in front of the post

Mic array (measured 2026-10-26, not modelled yet):
- ReSpeaker 4-mic circular board in a 3D-printed round holder, 78 across and 12.5 tall
- holder sits on a round shaft 12 thick that rises from the caster's swivel, so it shares the pivot point (x = -240, y = 0)
- top of the holder 147.5 off the floor, bottom at 135

Inside the frame (not on the deck): the RoboClaw motor controller, the battery and the drive motors.

Cables: nothing hangs past the frame's sides or rear. The only cables outside the frame are the cliff sensor
cables, which run from the front of the frame across to the bumper at its two ends.

Raspberry Pi 5 in a case, sitting on a Waveshare board (measured 2026-10-26, not modelled yet):
- case 91 front to back and 60 side to side (the long side runs front to back)
- top of the Pi 34 above the platform top (107 off the floor), including the Waveshare board under it
- wires and the camera cable on top reach another 32, so 66 above the platform top (139 off the floor), lightly pressed down
- back edge 73 forward of the platform rear (x = -143)
- right edge, at its switch that sticks out a little, 110 in from the platform's right edge (y = -26)

Voice LED indicator (custom printed box, shows listening, thinking and speaking; measured 2026-10-26, not modelled yet):
- box 22.5 side to side x 40.5 front to back, top about 26 above the platform top (99 off the floor)
- back edge 74 forward of the platform rear (x = -142)
- left edge 66 in from the platform's left edge (y = +70 to +47.5)
- wires come out of its top into the Pi's pins and reach the same 66 above the platform top

Power switch (rocker switch zip-tied to the outside of the rear-left corner; measured 2026-10-26, not modelled yet):
- sticks out 26 past the platform's left side (out to y = +162, just inside the left wheel's outer face at +166)
- sticks out about 9 past the platform rear (x = -225)
- with its wire connectors, reaches 72 forward of the platform rear along the left side (x = -144)
- runs the full height of the frame, 24.5 to 73 off the floor (the zip tie holds it a little crooked)

IMU (Adafruit BNO085 board 4754; 2026-12-27, on its new printed post; from the post's CAD model and Adafruit's board file, not a ruler):
- the board stands upright along the robot, 25.4 long x 22.86 tall, with its chip side against the post's low wall and the chip facing the robot's left (photo, 2026-12-27; the CAD model has it the other way round)
- the chip's x points forward, y down and z left, as the arrows printed on the board show; the row of pin holes marked BT to CS is the lower one
- chip middle 127.8 behind the axle (`x = -0.1278`), 114.9 left of the centreline (`y = +0.1149`)
- the board's lower edge is 21.3 above the frame top and the chip is 0.8 below the board's middle: 104.9 off the floor (`z = 0.1049`)
- before the rebuild (measured 2026-10-26) the board stood across the robot at x = -127.8, y = +112, about 124 off the floor

Lidar: RPLidar A1M8, 98.5 x 70 footprint per the datasheet, 55 tall measured; top at 205 and scan plane at 196, as measured above. It sits on a
3D-printed stand, top at 150, that will be replaced (model uses a 50 x 50 stand-in).

Lidar stand on today's cover (measured 2026-10-26; the CAD model still uses the stand-in):
- the lidar sits on a black plate held up by four hex posts, 5 across the flats, that go into the cover's flat top
- the posts make a trapezoid, 55 apart side to side at the front, 40 apart at the back, and 70 front to back (centre to centre)
- the front posts are about 7 behind the front edge of the lidar's round top (x ≈ -54), so the back posts are at x ≈ -124; hard to measure, so allow a few mm

Modelled in the CAD (2026-10-26): frame with the 3 mm deck plate, bumper with cliff boards and flush speaker,
wheels, caster fork and wheel, lidar and its plate-on-hex-posts stand, camera post with the centre ToF board,
side ToF boards and IMU on their posts, Pi case with a cable envelope on top, voice LED box, power switch,
mic array holder on its shaft.

Still assumed in the CAD model (measure when convenient):
- the printed cover under the lidar stand is not modelled, so the stand floats at its measured height with 10 mm posts
- lidar stand plate size (model uses 90 x 70 x 3)
- Pi cable envelope footprint (model uses 50 x 40 up to the measured 139)
- deck plate inset from the frame edge (model uses 3)

Printer: Bambu X2D, bed 256 x 256.
