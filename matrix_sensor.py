"""
matrix_sensor.py  -  the car's front 8x8 distance sensor, for the web page

The front of the car carries a DFRobot SEN0628: a VL53L7CX time-of-flight
matrix behind an RP2040, which plugs into the Pi over USB and streams an 8x8
grid of distances about 15 times a second, each frame as 8 lines of text:

    y0:8,11,4000,4000,4000,4000,4000,5,
    ...
    y7:623,604,598,4000,4000,611,630,642,

MatrixSensor reads that stream in a background thread and keeps the latest
frame, so its readers never wait on the serial port. The port comes and goes --
the sensor can be unplugged, or the Pi can boot before it enumerates -- so the
thread keeps looking for it and picks it up again whenever it appears.

Three things read it, all through the one sensor that start() registers as
`current`: DriveServer serves state() to the web page, telemetry.py logs the
frame to telemetry.log, and recorder.py writes it into the session CSV. Frames
are turned the right way up once, on the way in (see FLIP_X / FLIP_Y), so none
of them can disagree about which cell is which.

Distances are in mm, exactly as the sensor sends them:
    INVALID_MM (4000)   no reading: nothing within range, or too dark/reflective
    below MIN_MM        nearer than the sensor can measure: something on the lens

Nothing in here touches the car; it only reads. Only one program can hold the
port, so the server and matrix-sensor-test.py can't both run.
"""

import glob
import os
import re
import threading
import time

try:
    import serial
    SERIAL_OK = True
except ImportError:                 # no pyserial: the page just shows no sensor
    SERIAL_OK = False

PORT_GLOB = "/dev/serial/by-id/usb-Raspberry_Pi_Pico_*"  # stable, unlike ttyACM0
BAUD = 115200
SIZE = 8                 # the frame is SIZE x SIZE cells
INVALID_MM = 4000        # what the sensor sends for a cell it couldn't measure
MIN_MM = 20              # its minimum range; below this means "on the lens"
FAR_MM = 1200            # far end of the page's colour scale (not the sensor's)
# How the sensor is mounted on the car. Its rows arrive bottom-up, so the frame
# is turned over once, here, rather than in each of the places that read it --
# the page, telemetry.log and the recording all want the same picture: row 0 at
# the top, column 0 on the car's left. Set FLIP_X too if left and right turn out
# mirrored; everything downstream follows.
FLIP_X = False
FLIP_Y = True
STALE_S = 1.0            # no frame for this long: the sensor counts as down
RETRY_S = 1.0            # how often to look for the port again while it's gone
READ_TIMEOUT_S = 0.25    # also how quickly the thread notices stop()
ROW_RE = re.compile(r"^y([0-7]):((?:\d+,){7}\d+),?$")

# The sensor the rest of the program reads, set by the one that is start()ed.
# telemetry.py and recorder.py go through latest_frame() / frames_read() rather
# than being handed the object, as they do for car_control's sensor.
current = None


def latest_frame():
    """The newest frame from the car's matrix sensor, or None if there isn't
    one (no sensor started, or nothing for STALE_S)."""
    return current.frame() if current is not None else None


def frames_read():
    """How many frames the car's matrix sensor has read in all."""
    return current.frames_read() if current is not None else 0


def down_reason():
    """Why there is no usable frame, in words, or None when there is one."""
    if current is None:
        return "no sensor"
    state = current.state()
    return state["down_reason"] if not state["ok"] else None


def nearest(frame):
    """The nearest real distance in a frame and where it is, as
    (mm, row, col), or (None, None, None) if nothing measured."""
    best = (None, None, None)
    for y, row in enumerate(frame or []):
        for x, mm in enumerate(row):
            if MIN_MM <= mm < INVALID_MM and (best[0] is None or mm < best[0]):
                best = (mm, y, x)
    return best


def orient(frame):
    """One frame the way it sits on the car (see FLIP_X / FLIP_Y)."""
    rows = frame[::-1] if FLIP_Y else frame
    return [row[::-1] for row in rows] if FLIP_X else rows


def find_port():
    """The sensor's serial port, or None. By-id first (it names the device),
    falling back to the plain ACM ports."""
    ports = sorted(glob.glob(PORT_GLOB)) or sorted(glob.glob("/dev/ttyACM*"))
    return ports[0] if ports else None


class MatrixSensor:
    """Reads the front matrix sensor in a thread; state() is the latest frame.

    Everything the thread produces goes into one snapshot dict that is only
    ever replaced, never edited in place, so state() always sees a frame and
    its timestamp from the same moment without needing a lock.
    """

    def __init__(self, port=None):
        self._fixed_port = port          # given on the command line, if any
        self._thread = None
        self._stop = threading.Event()
        self._snap = {"port": None, "frame": None, "t": 0.0, "frames": 0,
                      "fps": 0.0, "bad": 0, "error": None}

    # ---- running ------------------------------------------------------------

    def start(self):
        """Start reading in the background. Returns False if pyserial is
        missing, in which case the page simply shows no front matrix."""
        global current
        if not SERIAL_OK or self._thread is not None:
            return False
        current = self
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="matrix-sensor",
                                        daemon=True)
        self._thread.start()
        return True

    def stop(self):
        """Stop reading and let go of the port."""
        global current
        if current is self:
            current = None
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2 * READ_TIMEOUT_S + 0.5)
            self._thread = None

    def _run(self):
        """Hold the port open and read frames; find it again whenever it goes."""
        while not self._stop.is_set():
            port = self._fixed_port or find_port()
            if port is None:
                self._fail(None, "not found on USB")
            else:
                try:
                    self._stream(port)
                except (serial.SerialException, OSError) as e:
                    self._fail(port, f"lost the sensor ({e})")
            self._stop.wait(RETRY_S)

    def _stream(self, port):
        """Read frames from `port` until stop() or the port fails. The sensor
        sends faster than the page is redrawn, so every frame is parsed and the
        newest simply replaces the last -- the page never shows an old one."""
        with serial.Serial(port, BAUD, timeout=READ_TIMEOUT_S) as ser:
            ser.reset_input_buffer()
            ser.read_until(b"\n")             # probably joined mid-line
            rows, buf = [], b""
            while not self._stop.is_set():
                buf += ser.read_until(b"\n")
                if not buf.endswith(b"\n"):
                    continue                  # timed out part-way: keep the piece
                line, buf = buf.decode("ascii", "replace").strip(), b""
                match = ROW_RE.match(line)
                if not match:
                    if line:
                        self._count_bad()
                    rows = []
                    continue
                y = int(match[1])
                if y == 0:
                    rows = []
                if y != len(rows):            # joined mid-frame, or lost a row
                    rows = []
                    continue
                rows.append([int(v) for v in match[2].split(",")])
                if len(rows) == SIZE:
                    self._publish(port, orient(rows))
                    rows = []

    # ---- the snapshot -------------------------------------------------------

    def _publish(self, port, frame):
        s = self._snap
        now = time.monotonic()
        fps = s["fps"]
        if s["t"]:                            # smooth it, as the test script does
            rate = 1 / max(now - s["t"], 1e-3)
            fps = rate if not fps else 0.95 * fps + 0.05 * rate
        self._snap = {**s, "port": port, "frame": frame, "t": now,
                      "frames": s["frames"] + 1, "fps": fps, "error": None}

    def _count_bad(self):
        self._snap = {**self._snap, "bad": self._snap["bad"] + 1}

    def _fail(self, port, error):
        self._snap = {**self._snap, "port": port, "error": error, "fps": 0.0}

    # ---- what the page is told -----------------------------------------------

    def frame(self):
        """The newest frame (SIZE rows of SIZE, mm, in the car's orientation),
        or None if none has arrived for STALE_S. Cheap enough for the recorder
        to call on every tick, unlike state()."""
        s = self._snap
        if not s["t"] or time.monotonic() - s["t"] > STALE_S:
            return None
        return s["frame"]

    def frames_read(self):
        """How many frames have arrived, so a reader can tell a fresh frame
        from the same one seen again."""
        return self._snap["frames"]

    def state(self):
        """The latest frame and how the stream is doing, for GET /state and the
        page's front-matrix box. `frame` is None unless it is fresh, so the
        page can never show distances that have stopped being true."""
        s = self._snap
        age = (time.monotonic() - s["t"]) if s["t"] else None
        ok = age is not None and age <= STALE_S
        cells = [mm for row in s["frame"] or [] for mm in row]
        valid = [mm for mm in cells if MIN_MM <= mm < INVALID_MM]
        close = sum(mm < MIN_MM for mm in cells)
        return {
            "size": SIZE,
            "present": s["port"] is not None,
            "ok": ok,
            "down_reason": None if ok else self._down_reason(s, age),
            "port": os.path.basename(s["port"]) if s["port"] else None,
            "frame": s["frame"] if ok else None,     # 8 rows of 8, in mm
            "nearest_mm": min(valid) if ok and valid else None,
            "valid": len(valid) if ok else 0,        # cells with a real distance
            "close": close if ok else 0,             # cells under MIN_MM
            "fps": round(s["fps"], 1) if ok else None,
            "frames": s["frames"],
            "bad_lines": s["bad"],
            "invalid_mm": INVALID_MM,
            "min_mm": MIN_MM,
            "far_mm": FAR_MM,
        }

    @staticmethod
    def _down_reason(s, age):
        """Why state()["ok"] is False, in words."""
        if not SERIAL_OK:
            return "pyserial not installed"
        if s["error"] is not None:
            return s["error"]
        if s["port"] is None:
            return "not found on USB"
        if age is None:
            return "no frame yet"
        return f"no frame for {age:.1f} s"
