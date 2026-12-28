"""
PS5 (DualSense) and Xbox 360 controller driver using evdev.

Reads joystick/button inputs and provides a clean interface.
The PS5 controller connects over Bluetooth, the Xbox 360 one through its USB receiver.

The controller shows up as /dev/input/eventX - this driver finds it automatically.
Buttons use their Xbox names: on the PS5 controller lb is L1 and rb is R1.
"""

import logging
import subprocess
import threading
import time
from dataclasses import dataclass
from select import select
from typing import Callable

try:
    from evdev import InputDevice, ecodes, list_devices
except ModuleNotFoundError:
    InputDevice = None
    list_devices = None

    class ecodes:
        EV_KEY = 1
        EV_ABS = 3
        ABS_X = 0
        ABS_Y = 1
        ABS_Z = 2
        ABS_RX = 3
        ABS_RY = 4
        ABS_RZ = 5
        ABS_HAT0X = 16
        ABS_HAT0Y = 17
        BTN_SOUTH = 304
        BTN_EAST = 305
        BTN_NORTH = 307
        BTN_WEST = 308
        BTN_TL = 310
        BTN_TR = 311
        BTN_SELECT = 314
        BTN_START = 315
        BTN_MODE = 316
        BTN_THUMBL = 317
        BTN_THUMBR = 318

log = logging.getLogger(__name__)

# Linux can take many seconds to report a lost Bluetooth link. The DualSense's
# motion sensors report constantly, so this much silence means the link is gone.
LINK_TIMEOUT_SECONDS = 0.5

# The DualSense is being moved when its turning speed changes by more than this
# within a second. Lying still it changes by 0.3 (scripts/diagnostics/controller-motion.py).
MOVING_DEGREES_PER_SECOND = 2.0
GYRO_AXES = (ecodes.ABS_RX, ecodes.ABS_RY, ecodes.ABS_RZ)


@dataclass
class ControllerState:
    """Current state of all controller inputs."""
    
    # Sticks: -1.0 to 1.0
    left_stick_x: float = 0.0
    left_stick_y: float = 0.0
    right_stick_x: float = 0.0
    right_stick_y: float = 0.0
    
    # Triggers: 0.0 to 1.0
    left_trigger: float = 0.0
    right_trigger: float = 0.0
    
    # D-pad: -1, 0, or 1
    dpad_x: int = 0
    dpad_y: int = 0
    
    # Buttons: True if pressed
    a: bool = False
    b: bool = False
    x: bool = False
    y: bool = False
    lb: bool = False
    rb: bool = False
    back: bool = False
    start: bool = False
    guide: bool = False
    left_stick_click: bool = False
    right_stick_click: bool = False

    # True while the controller itself is being moved (PS5 only)
    moving: bool = False


class ControllerDriver:
    """
    PS5 and Xbox 360 controller input handler.
    
    Runs a background thread that reads events and updates state.
    """
    
    # Xbox 360 controller identifiers
    XBOX_NAMES = ["xbox", "x-box", "microsoft"]
    
    # The DualSense's motion sensors and touchpad are separate devices with longer names
    DUALSENSE_NAME = "dualsense wireless controller"
    
    # Axis codes (the same on both controllers)
    AXIS_LEFT_X = ecodes.ABS_X
    AXIS_LEFT_Y = ecodes.ABS_Y
    AXIS_RIGHT_X = ecodes.ABS_RX
    AXIS_RIGHT_Y = ecodes.ABS_RY
    AXIS_LEFT_TRIGGER = ecodes.ABS_Z
    AXIS_RIGHT_TRIGGER = ecodes.ABS_RZ
    AXIS_DPAD_X = ecodes.ABS_HAT0X
    AXIS_DPAD_Y = ecodes.ABS_HAT0Y
    
    # Trigger range
    TRIGGER_MAX = 255
    
    # Button codes
    BTN_A = ecodes.BTN_SOUTH
    BTN_B = ecodes.BTN_EAST
    BTN_X = ecodes.BTN_WEST
    BTN_Y = ecodes.BTN_NORTH
    BTN_LB = ecodes.BTN_TL
    BTN_RB = ecodes.BTN_TR
    BTN_BACK = ecodes.BTN_SELECT
    BTN_START = ecodes.BTN_START
    BTN_GUIDE = ecodes.BTN_MODE
    BTN_LEFT_STICK = ecodes.BTN_THUMBL
    BTN_RIGHT_STICK = ecodes.BTN_THUMBR
    
    def __init__(self, deadzone: float = 0.1, device_path: str | None = None):
        """
        Initialize the controller driver.
        
        Args:
            deadzone: Stick deadzone (values below this are treated as 0)
        """
        self.deadzone = deadzone
        self.device_path = device_path
        self.state = ControllerState()
        self.device: InputDevice | None = None
        self.motion_sensors: InputDevice | None = None  # DualSense only
        self.gyro_steps_per_degree = 1024  # per degree a second; read from the controller on connect
        # each gyro axis's lowest and highest reading in the second being watched
        self.gyro_range: dict[int, tuple[int, int]] = {}
        self.gyro_second_ends_at = 0.0
        self.stick_min = -32768
        self.stick_max = 32767
        self._running = False
        self._thread: threading.Thread | None = None
        self._on_disconnect: Callable[[], None] | None = None
        self.disconnect_reason: str | None = None
    
    def find_controller(self) -> str | None:
        """Find a PS5 or Xbox 360 controller device path."""
        if self.device_path:
            return self.device_path

        if list_devices is None:
            raise RuntimeError("evdev is not installed; run setup.sh to install controller support.")

        for path in list_devices():
            device = None
            try:
                device = InputDevice(path)
                name = device.name.lower()
                if name.endswith(self.DUALSENSE_NAME) or any(xbox in name for xbox in self.XBOX_NAMES):
                    return path
            except PermissionError as exc:
                raise RuntimeError(f"Permission denied reading {path}; run setup.sh and log back in.") from exc
            except Exception:
                continue
            finally:
                if device is not None:
                    device.close()
        return None
    
    def connect(self) -> bool:
        """
        Find and connect to a PS5 or Xbox 360 controller.
        
        Returns:
            True if connected, False if no controller found.
        """
        path = self.find_controller()
        if path is None:
            return False
        
        if InputDevice is None:
            raise RuntimeError("evdev is not installed; run setup.sh to install controller support.")

        try:
            self.device = InputDevice(path)
            stick = self.device.absinfo(self.AXIS_LEFT_X)
            if self.device.name.lower().endswith(self.DUALSENSE_NAME):
                self.motion_sensors = self._open_motion_sensors()
                self.gyro_steps_per_degree = self.motion_sensors.absinfo(ecodes.ABS_RX).resolution
        except PermissionError as exc:
            raise RuntimeError(f"Permission denied reading {path}; run setup.sh and log back in.") from exc
        except OSError:
            self.stop()
            return False

        self.stick_min = stick.min
        self.stick_max = stick.max
        self.state = ControllerState()
        return True

    def _open_motion_sensors(self) -> InputDevice:
        """Open the DualSense's motion sensors, or raise OSError if they aren't there or aren't reporting."""
        for path in list_devices():
            device = InputDevice(path)
            if device.name == f"{self.device.name} Motion Sensors" and device.uniq == self.device.uniq:
                # After a lost link the devices linger, silent, until Linux gives up on them.
                if select([device], [], [], LINK_TIMEOUT_SECONDS)[0]:
                    return device
            device.close()
        raise OSError("DualSense motion sensors are not reporting")
    
    def start(self, on_disconnect: Callable[[], None] | None = None):
        """
        Start reading controller input in a background thread.
        
        Args:
            on_disconnect: Optional callback when controller disconnects
        """
        if self.device is None:
            raise RuntimeError("Not connected - call connect() first")
        
        self._on_disconnect = on_disconnect
        self._running = True
        self.disconnect_reason = None
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def reader_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def power_off(self):
        """Turn a PS5 controller off by dropping its Bluetooth link. Its PS button turns it back on.

        Unlike the Xbox controller, it never turns itself off while it is connected.
        """
        if self.motion_sensors is None:
            return
        try:
            # uniq is the controller's Bluetooth address; bluetoothctl says in our log how it went
            subprocess.run(["bluetoothctl", "disconnect", self.device.uniq], timeout=10, check=True)
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("could not turn the controller off: %s", exc)
            return
        log.info("turned the controller off")
    
    def stop(self):
        """Stop reading controller input and release the device."""
        self._running = False
        # Close the device first: the reader blocks on the fd, so this is what
        # actually wakes it. Joining before closing would eat the full timeout.
        if self.device is not None:
            self.device.close()
            self.device = None
        if self.motion_sensors is not None:
            self.motion_sensors.close()
            self.motion_sensors = None
        if self._thread:
            self._thread.join(timeout=1.0)
            self._thread = None
    
    def _apply_deadzone(self, value: float) -> float:
        """Apply deadzone to stick value."""
        if abs(value) < self.deadzone:
            return 0.0
        return value
    
    def _normalize_stick(self, value: int) -> float:
        """Convert raw stick value to -1.0..1.0 range."""
        normalized = (value - self.stick_min) / (self.stick_max - self.stick_min)
        normalized = (normalized * 2) - 1  # Convert 0..1 to -1..1
        return self._apply_deadzone(normalized)
    
    def _normalize_trigger(self, value: int) -> float:
        """Convert raw trigger value to 0.0..1.0 range."""
        return value / self.TRIGGER_MAX
    
    def _dualsense_events(self):
        """Yield controller events, raising OSError once the whole controller goes quiet."""
        while self._running:
            time.sleep(0.01)  # the motion sensors report about 750 times a second; batch them
            ready = select([self.device, self.motion_sensors], [], [], LINK_TIMEOUT_SECONDS)[0]
            if not ready:
                raise OSError(f"nothing from the controller for {LINK_TIMEOUT_SECONDS} s")
            if self.motion_sensors in ready:
                self._note_motion(self.motion_sensors.read())
            if self.device in ready:
                yield from self.device.read()

    def _note_motion(self, events):
        """Work out from the gyro whether the controller is being moved."""
        for event in events:
            if event.type == ecodes.EV_ABS and event.code in GYRO_AXES:
                lowest, highest = self.gyro_range.get(event.code, (event.value, event.value))
                self.gyro_range[event.code] = (min(lowest, event.value), max(highest, event.value))
        widest = max((highest - lowest for lowest, highest in self.gyro_range.values()), default=0)
        moved = widest > MOVING_DEGREES_PER_SECOND * self.gyro_steps_per_degree
        if moved:
            self.state.moving = True
        if time.monotonic() >= self.gyro_second_ends_at:
            self.state.moving = moved
            self.gyro_range = {}
            self.gyro_second_ends_at = time.monotonic() + 1.0

    def _read_loop(self):
        """Background thread that reads controller events."""
        try:
            for event in self._dualsense_events() if self.motion_sensors else self.device.read_loop():
                if not self._running:
                    break
                
                if event.type == ecodes.EV_ABS:
                    self._handle_axis(event.code, event.value)
                elif event.type == ecodes.EV_KEY:
                    self._handle_button(event.code, event.value)
        except OSError as exc:
            if self._running:
                self._notify_disconnect(f"controller input read failed: {exc}")
        except Exception as exc:
            if self._running:
                self._notify_disconnect(f"controller input reader crashed: {exc}")
        else:
            if self._running:
                self._notify_disconnect("controller input reader exited")

    def _notify_disconnect(self, reason: str):
        self.disconnect_reason = reason
        if self._on_disconnect:
            self._on_disconnect()
    
    def _handle_axis(self, code: int, value: int):
        """Handle axis (stick/trigger/dpad) event."""
        if code == self.AXIS_LEFT_X:
            self.state.left_stick_x = self._normalize_stick(value)
        elif code == self.AXIS_LEFT_Y:
            self.state.left_stick_y = self._normalize_stick(value)
        elif code == self.AXIS_RIGHT_X:
            self.state.right_stick_x = self._normalize_stick(value)
        elif code == self.AXIS_RIGHT_Y:
            self.state.right_stick_y = self._normalize_stick(value)
        elif code == self.AXIS_LEFT_TRIGGER:
            self.state.left_trigger = self._normalize_trigger(value)
        elif code == self.AXIS_RIGHT_TRIGGER:
            self.state.right_trigger = self._normalize_trigger(value)
        elif code == self.AXIS_DPAD_X:
            self.state.dpad_x = value
        elif code == self.AXIS_DPAD_Y:
            self.state.dpad_y = value
    
    def _handle_button(self, code: int, value: int):
        """Handle button press/release event."""
        # EV_KEY values: 0 = release, 1 = press, 2 = autorepeat (still held).
        pressed = value != 0
        
        if code == self.BTN_A:
            self.state.a = pressed
        elif code == self.BTN_B:
            self.state.b = pressed
        elif code == self.BTN_X:
            self.state.x = pressed
        elif code == self.BTN_Y:
            self.state.y = pressed
        elif code == self.BTN_LB:
            self.state.lb = pressed
        elif code == self.BTN_RB:
            self.state.rb = pressed
        elif code == self.BTN_BACK:
            self.state.back = pressed
        elif code == self.BTN_START:
            self.state.start = pressed
        elif code == self.BTN_GUIDE:
            self.state.guide = pressed
        elif code == self.BTN_LEFT_STICK:
            self.state.left_stick_click = pressed
        elif code == self.BTN_RIGHT_STICK:
            self.state.right_stick_click = pressed
    
    def cleanup(self):
        """Stop reading and release resources."""
        self.stop()
