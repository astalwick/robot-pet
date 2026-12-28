"""Single source of truth for the robot's physical geometry.

Pure constants and small frozen dataclasses — no hardware, no framework imports.
This survives the ROS2 migration unchanged and feeds the eventual URDF/TF tree,
the differential-drive odometry (control/odometry.py), and the velocity
kinematics (control/differential_drive.py).

Coordinate frame: REP-103 `base_link`. Origin is the drive-axle midpoint at
ground level, on the centerline. +x is forward, +y is left, +z is up. Angles are
radians, distances meters. Positive yaw is counterclockwise; positive pitch tilts
a sensor's forward/measurement axis downward (rotation about +y in a z-up frame).
"""

from __future__ import annotations

import math
from dataclasses import dataclass


# --- Drive train ---------------------------------------------------------

# 5203-2402-0019 motors (537.7 counts per output-shaft revolution) with nominal
# 96 mm Hogback wheels mounted directly on the output shaft. Calibrated
# 2026-10-25 on tile: three 2.0 m encoder moves measured 2.105, 2.101 and
# 2.102 m, so the effective diameter is 4.35 % over nominal. This scales every
# distance move and odometry.
WHEEL_DIAMETER_METERS = 0.1002
WHEEL_RADIUS_METERS = WHEEL_DIAMETER_METERS / 2
ENCODER_COUNTS_PER_WHEEL_REVOLUTION = 537.7
ENCODER_COUNTS_PER_METER = ENCODER_COUNTS_PER_WHEEL_REVOLUTION / (math.pi * WHEEL_DIAMETER_METERS)

# Effective track width, calibrated 2026-10-25 on tile with
# scripts/diagnostics/motion-turn.py --timed: four open-loop three-revolution
# turns, two each way, all implied 0.3200 m from the wheel-distance difference
# against the IMU. (IMU-closed `turn` runs scattered 0.316 to 0.321 because the
# overshoot correction reverses the wheels.) The wheel centres measure
# 0.308 m (2026-10-26); the wide contact patch scrubs in a turn, which is why the effective
# width is larger. Only affects heading in odometry and the twist-to-wheel-speed
# split, not straight-line distance.
TRACK_WIDTH_METERS = 0.320


# --- Body footprint (for the nav costmap; loose tolerance) ---------------

# Measured 2026-10-26 (docs/robot dimensions.md). The bumper front face sits 51 mm
# ahead of the drive axle (the base_link origin). The front edge is the head: its
# neck stands on the axle, and turned, tilted and rolled as far as its servos go,
# its shell reaches 110 mm from the neck (from the head's CAD model, 2026-12-27;
# looking straight ahead and level its face is 88 mm ahead). The rear edge is the
# caster wheel swung fully back, 335 mm behind the bumper face. The wheels make
# it 332 mm wide.
BUMPER_FRONT_X_METERS = 0.051
FOOTPRINT_FRONT_X_METERS = 0.110
FOOTPRINT_REAR_X_METERS = -0.284
FOOTPRINT_HALF_WIDTH_METERS = 0.166


# --- Sensor mounts -------------------------------------------------------

@dataclass(frozen=True)
class SensorMount:
    """One sensor's pose in base_link (REP-103), meters and radians.

    `name` matches the sensor name in sensors.json so a future TF publisher can
    join a mount to its live reading. `pitch` is positive for a downward-facing
    sensor (e.g. the cliff ToFs point their beam 35 degrees below horizontal).
    """

    name: str
    x: float
    y: float
    z: float
    yaw: float = 0.0
    pitch: float = 0.0


CLIFF_DOWN_PITCH = math.radians(35)

# Each ToF's pose is the middle of its chip's top face, worked out on 2026-12-27
# from the printed mounts' CAD models and the boards' design files, not a ruler;
# photos of the mounted boards agree. The chip sits in the middle of its board,
# with its two windows (laser out, light back in) 1.5 mm above and below that
# middle. The left board hangs upside down, so its laser is the upper window.
#
# Forward VL53L1X ToFs (Adafruit 3967) look straight ahead. The side boards stand
# on printed posts, 24 mm in from the frame sides and 110.4 mm behind the bumper
# face (so they land behind the axle). The center board hangs on the front of the
# head's base, 18.8 mm behind the bumper face.
#
# Cliff VL53L0X ToFs (Seeed Grove) are screwed behind the slanted plates on the
# bumper ends and look through a window in them, 35 degrees down. From the
# bumper's own model; the October ruler said 8 mm further forward and 7 mm
# further out.
SENSOR_MOUNTS: tuple[SensorMount, ...] = (
    SensorMount("forward_left", x=-0.0594, y=0.112, z=0.1084),
    SensorMount("forward_center", x=0.0322, y=0.0, z=0.099),
    SensorMount("forward_right", x=-0.0594, y=-0.112, z=0.1084),
    SensorMount("cliff_left", x=0.052, y=0.121, z=0.0685, pitch=CLIFF_DOWN_PITCH),
    SensorMount("cliff_right", x=0.052, y=-0.121, z=0.0685, pitch=CLIFF_DOWN_PITCH),
)

# RPLidar A1 on its bridge over the rear channel, from the body's CAD model
# (2026-12-27): rotation centre 192 mm behind the axle on the centreline, scan
# plane 170 mm above the floor. The lidar agrees on the 192: the neck tube stands
# on the axle, and it reads the tube's near side 186 mm away, 6 mm short of its
# middle. The 170 rests on the CAD's estimate of where the beam is inside the
# scanner. The motor and cable point backwards, so the A1's 0 degree mark faces
# forward (yaw 0). It reads the neck at 2 degrees, not 0; why is not known yet.
LIDAR_MOUNT = SensorMount("laser", x=-0.192, y=0.0, z=0.170)

# BNO085 board (Adafruit 4754) standing upright on a printed post near the
# rear-left of the deck, its chip facing the robot's left (a photo shows it; the
# CAD model has it facing right). The pose is the middle of the chip, from the
# post's CAD model and the board's design file (2026-12-27): 127.8 mm behind the
# axle, 114.9 mm left of the centreline and 104.9 mm above the floor (the chip
# sits 0.8 mm below the board's middle). How the chip's axes map to yaw, pitch
# and roll is in drivers/imu.py.
IMU_MOUNT = SensorMount("imu_link", x=-0.1278, y=0.1149, z=0.1049)
