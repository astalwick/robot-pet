"""
Head driver: three Waveshare SC09 servos through the Bus Servo Adapter (A), over USB.

The servos stick and hop when they are fed slow or tiny moves. So a joint gets one
command to glide all the way to its limit, and another to stop just ahead of where it is.
`point` glides the joints to given angles instead, and `angles` reads where they are.
"""

from lib.log import setup_logging


log = setup_logging("head")

PORT = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_5B14113391-if00"
REPLY_TIMEOUT_SECONDS = 0.01  # short, because robot-head waits for it between everything else it does

# Servo ID, lowest and highest angle. Every limit was reached on the real head.
JOINTS = (
    (1, -120, 120),  # pan: plus is the head's right
    (2, -25, 25),  # roll: plus is the head's left
    (3, -40, 65),  # tilt: plus is up
)

READ, WRITE = 2, 3

# Addresses from https://docs.waveshare.com/Memory_Map_Explanation/SC_Servo_Memory_Map_Explanation
TORQUE = 40
TARGET = 42  # position, time and speed, two bytes each, high byte first
POSITION = 56

MIDDLE = 511
STEPS_PER_DEGREE = 1024 / 300
DEGREES_PER_SECOND = 60  # below 45 the servos start to stick
SPEED = round(DEGREES_PER_SECOND * STEPS_PER_DEGREE)
COAST = round(3 * STEPS_PER_DEGREE)  # stop this far ahead: a moving joint told to stop right here jerks back


class HeadDriver:
    def __init__(self):
        self.port = None
        self.directions = [0, 0, 0]
        self.answering = True

    def steer(self, directions):
        """Move pan, roll and tilt: 1 toward the highest angle, -1 toward the lowest, 0 to stay put.
        "center" moves a joint to its middle. It carries on there by itself if 0 comes next.

        Call it over and over: only changes are sent, and a change that fails is sent again next time.
        """
        for joint, direction in enumerate(directions):
            if direction == self.directions[joint]:
                continue
            try:
                self._steer_joint(joint, direction)
            except OSError as exc:  # pyserial's errors are OSErrors too
                if self.answering:
                    log.warning("head isn't answering: %s", exc)
                self.answering = False
                continue
            self.directions[joint] = direction
            if not self.answering:
                log.info("head is answering again")
            self.answering = True

    def _steer_joint(self, joint, direction):
        if direction == 0 and self.directions[joint] == "center":
            return

        servo_id, lowest, highest = JOINTS[joint]
        lowest = round(MIDDLE + lowest * STEPS_PER_DEGREE)
        highest = round(MIDDLE + highest * STEPS_PER_DEGREE)
        if direction == "center":
            target = MIDDLE
        elif direction == 0:
            position = int.from_bytes(self._send(servo_id, READ, POSITION, 2), "big")
            target = max(lowest, min(highest, position + self.directions[joint] * COAST))
        else:
            target = highest if direction > 0 else lowest
        self._send(servo_id, WRITE, TARGET, *target.to_bytes(2, "big"), 0, 0, *SPEED.to_bytes(2, "big"))
        self._send(servo_id, WRITE, TORQUE, 1)

    def point(self, angles):
        """Glide pan, roll and tilt to these angles in degrees, each kept within its joint's limits.
        None leaves a joint alone. Returns the angles that were sent.

        Raises OSError when a servo doesn't answer, as when the servos have no power.
        """
        sent = []
        for (servo_id, lowest, highest), angle in zip(JOINTS, angles, strict=True):
            if angle is not None:
                angle = max(lowest, min(highest, angle))
                target = round(MIDDLE + angle * STEPS_PER_DEGREE)
                self._send(servo_id, WRITE, TARGET, *target.to_bytes(2, "big"), 0, 0, *SPEED.to_bytes(2, "big"))
                self._send(servo_id, WRITE, TORQUE, 1)
            sent.append(angle)
        return sent

    def angles(self):
        """Where pan, roll and tilt are now, in degrees. Raises OSError when a servo doesn't answer."""
        return [
            (int.from_bytes(self._send(servo_id, READ, POSITION, 2), "big") - MIDDLE) / STEPS_PER_DEGREE
            for servo_id, _lowest, _highest in JOINTS
        ]

    def _send(self, servo_id, instruction, *values):
        """Send one command and return the data in the servo's reply."""
        body = bytes([servo_id, len(values) + 2, instruction, *values])
        try:
            if self.port is None:
                import serial

                self.port = serial.Serial(PORT, 1_000_000, timeout=REPLY_TIMEOUT_SECONDS, write_timeout=REPLY_TIMEOUT_SECONDS)
            self.port.reset_input_buffer()
            self.port.write(b"\xff\xff" + body + bytes([~sum(body) & 0xFF]))
            header = self.port.read(4)
            rest = self.port.read(header[3]) if len(header) == 4 else b""
        except OSError:
            self.cleanup()  # unplugged: open it afresh next time
            raise

        if not rest or header[:3] != bytes([0xFF, 0xFF, servo_id]) or len(rest) != header[3]:
            raise OSError(f"no answer from servo {servo_id}")
        if ~sum(header[2:] + rest[:-1]) & 0xFF != rest[-1]:
            raise OSError(f"garbled answer from servo {servo_id}")
        return rest[1:-1]

    def cleanup(self):
        if self.port is not None:
            self.port.close()
            self.port = None
