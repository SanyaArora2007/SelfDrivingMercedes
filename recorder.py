"""
recorder.py  -  Self-Driving Mercedes: driving-session recorder (training data)

Writes one CSV file per manual-driving session to data/ next to the scripts,
one row per tick of the manual driver's send loop (20 a second). Each row
pairs what the car sensed with what was commanded on that same tick, so a row
is one (observation, action) sample.

    data/drive_2026-12-19_10-30-05.csv     (named after when control was taken)

A session longer than MAX_SESSION_S carries on in a new file, whose first row
has the event CONTINUED (and the previous file's name as its note).

Both of the car's distance sensors are in every row: the single back distance,
and all 64 cells of the front 8x8 matrix (matrix_sensor.py), so a row holds the
whole picture the car had on that tick.

Columns (units are in the names; a blank cell means "not known"):
    timestamp         local time, to the millisecond: 2026-12-19 10:30:05.123
    t_s               seconds since the session started
    back_mm           back distance, raw (8190 or more = nothing in range)
    back_new          1 if the back sensor took a new reading since the last row
    front_nearest_mm  nearest measured cell of the front matrix
    front_new         1 if a new matrix frame arrived since the last row
    vel               drive motor velocity, the brick's raw units (signed)
    speed_ms          estimated ground speed (m/s, signed; manual_control.speed_ms)
    drive_a           drive motor current (A)
    steer_deg         steering motor angle from straight ahead (+ = right)
    steer_frac        that angle as a fraction of the side's lock (-1 .. +1)
    vbat              battery voltage (V)
    battery_level     the brick's battery level: 0 empty (motors disabled),
                      1 low, 2 medium, 3 full
    accel_x_g, accel_y_g, accel_z_g
                      the brick's accelerometer (g), in the brick's own axes
    status_age_ms     how old the brick's latest status report is
    speed_level       commanded speed level (-6 .. +6)
    steer_level       commanded steering level (-2 .. +2)
    gear              selected gear: 1 Drive, -1 Reverse (the speed level's
                      sign, and the direction "faster" goes from 0)
    drive_pwm         drive PWM sent this tick (signed)
    steer_target_deg  steering target sent this tick, from straight ahead
    brake             1 if the drive was braked this tick (speed level 0)
    stop_mm           back-sensor stop distance at the measured speed
    event             what happened since the last row: ENGAGE, a pad button
                      (FASTER_LEFT, GEAR_R, STOP, ...), SAFETY_STOP, STALL, RECENTER,
                      TRIM, FRONT_DOWN / FRONT_OK and BACK_DOWN / BACK_OK (a
                      sensor going away and coming back), IDLE_RELEASE (the last
                      row before control was released for being idle),
                      CONTINUED (first row of a file that continues a long
                      session); several are joined with "|"
    note              details for the events, e.g. a safety stop's reason, or
                      "auto: gear change" on the SLOWER / GEAR_x / STRAIGHT /
                      FASTER
                      steps the driver takes by itself when the gear is
                      changed on the move
    front_r0c0 .. front_r7c7
                      the front matrix, one column per cell, in mm: r0 is the
                      top row and c0 the car's left, as matrix_sensor.py turns
                      the frame the right way up. A cell the sensor couldn't
                      measure is matrix_sensor.INVALID_MM (4000), left as sent
                      rather than blanked, so "nothing in range" stays
                      distinguishable from "no frame at all" (which blanks the
                      whole block). They come last so the columns above stay
                      where they were and easy to read.

The human-readable event log (telemetry.log) is written as before; this is
the machine-readable side.
"""

import csv
import os
import re
import time
from collections import deque

import car_control
import manual_control
import matrix_sensor
from car_control import DRIVE_PORT, STEER_PORT

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
FILE_RE = re.compile(r"^drive_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(_\d+)?\.csv$")

# One column per matrix cell, named by row and column: front_r0c0 .. front_r7c7.
MATRIX_COLUMNS = tuple(f"front_r{y}c{x}" for y in range(matrix_sensor.SIZE)
                       for x in range(matrix_sensor.SIZE))

COLUMNS = ("timestamp", "t_s", "back_mm", "back_new", "front_nearest_mm",
           "front_new", "vel", "speed_ms",
           "drive_a", "steer_deg", "steer_frac", "vbat", "battery_level",
           "accel_x_g", "accel_y_g", "accel_z_g", "status_age_ms",
           "speed_level", "steer_level", "gear", "drive_pwm", "steer_target_deg",
           "brake", "stop_mm", "event", "note") + MATRIX_COLUMNS

MAX_SESSION_S = 30 * 60 # start a new file after this long
LIVE_EVERY = 5          # publish every 5th row to the page (4 a second) ...
RATE_WINDOW_S = 2.0     # ... and measure the row rate over this long


def _cell(v, digits=None):
    if v is None:
        return ""
    if digits is not None:
        return f"{v:.{digits}f}"
    return v


def _port(key, port):
    v = car_control.latest_status.get(key, [])
    return v[port - 1] if len(v) >= port else None


class Recorder:
    """One CSV file at a time. start() opens a new session file, row() appends
    a tick, event() queues an event for the next row, stop() closes it.
    `publish(dict)` gets session starts and stops, and every LIVE_EVERY-th row
    (plus every row with an event) for the page."""

    def __init__(self, data_dir=DATA_DIR, publish=None):
        self.data_dir = data_dir
        self.publish = publish
        self.file = None
        self.writer = None
        self.name = None
        self.rows = 0
        self.started = 0.0          # monotonic
        self.events, self.notes = [], []
        self.last_readings = 0
        self.last_frames = 0        # matrix frames read as of the last row
        self.tick_times = deque()

    @property
    def active(self):
        return self.file is not None

    def start(self, first_event="ENGAGE", note=""):
        """Open a new session file (closing any open one first). Its first
        row carries `first_event` (and `note`)."""
        self.stop()
        os.makedirs(self.data_dir, exist_ok=True)
        base = time.strftime("drive_%Y-%m-%d_%H-%M-%S")
        name, n = f"{base}.csv", 1
        while os.path.exists(os.path.join(self.data_dir, name)):
            n += 1
            name = f"{base}_{n}.csv"
        self.file = open(os.path.join(self.data_dir, name), "w", newline="",
                         buffering=1)
        self.writer = csv.writer(self.file)
        self.writer.writerow(COLUMNS)
        self.name, self.rows = name, 0
        self.started = time.monotonic()
        self.events, self.notes = [first_event], [note] if note else []
        self.last_readings = car_control.sensor_stats["readings"]
        self.last_frames = matrix_sensor.frames_read()
        self.tick_times.clear()
        print(f"Recording to data/{name}")
        self._publish({"type": "start", "file": name})
        return name

    def event(self, name, note=""):
        """Queue an event (and its details) for the next row."""
        if self.active:
            self.events.append(name)
            if note:
                self.notes.append(note)

    def row(self, driver, pwm, target, brake):
        """Append the row for one tick of the manual driver, which has just
        sent drive `pwm`, steering servo `target` and `brake`."""
        if not self.active:
            return
        if time.monotonic() - self.started >= MAX_SESSION_S:
            previous = self.name
            self.stop()
            self.start("CONTINUED", f"continues {previous}")
        now_wall, now = time.time(), time.monotonic()
        cal = car_control.steer_cal
        center = cal["center"]
        mm = car_control.read_distance()
        readings = car_control.sensor_stats["readings"]
        frame = matrix_sensor.latest_frame()
        frames = matrix_sensor.frames_read()
        nearest_mm = matrix_sensor.nearest(frame)[0] if frame else None
        vel = _port("vel", DRIVE_PORT)
        pos = _port("pos", STEER_PORT)
        frac = None
        if pos is not None:
            lock = cal["lock_right"] if pos >= center else cal["lock_left"]
            frac = (pos - center) / lock if lock else None
        kept = car_control.status_stats["kept_at"]
        accel = car_control.latest_status.get("accel_g") or [None] * 3
        stamp = (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now_wall))
                 + f".{int(now_wall % 1 * 1000):03d}")
        values = {
            "timestamp": stamp,
            "t_s": round(now - self.started, 3),
            "back_mm": mm,
            "back_new": int(readings != self.last_readings),
            # Only a frame that is actually here can be a new one: without the
            # sensor the count reads 0, which would otherwise look like a change.
            "front_nearest_mm": nearest_mm,
            "front_new": int(frame is not None and frames != self.last_frames),
            "vel": vel,
            "speed_ms": None if vel is None else manual_control.speed_ms(vel),
            "drive_a": car_control.drive_current(),
            "steer_deg": None if pos is None else round(pos - center),
            "steer_frac": None if frac is None else round(frac, 3),
            "vbat": car_control.latest_status.get("vbat"),
            "battery_level": car_control.battery["level"],
            "accel_x_g": accel[0], "accel_y_g": accel[1], "accel_z_g": accel[2],
            "status_age_ms": None if kept is None else round((now - kept) * 1000),
            "speed_level": driver.speed,
            "steer_level": driver.steer,
            "gear": driver.gear,
            "drive_pwm": pwm,
            "steer_target_deg": round(target - center, 1),
            "brake": int(bool(brake)),
            "stop_mm": manual_control.stop_distance(vel),
            "event": "|".join(self.events),
            "note": "; ".join(self.notes),
        }
        # A frame is written cell by cell; with no frame the whole block is
        # blank, which is not the same as a frame of unmeasured (4000) cells.
        cells = [mm for row in frame for mm in row] if frame else [""] * len(MATRIX_COLUMNS)
        self.writer.writerow([
            values["timestamp"], f"{values['t_s']:.3f}", _cell(mm),
            values["back_new"], _cell(nearest_mm), values["front_new"],
            _cell(vel), _cell(values["speed_ms"], 2),
            _cell(values["drive_a"], 2), _cell(values["steer_deg"]),
            _cell(values["steer_frac"], 3), _cell(values["vbat"], 2),
            _cell(values["battery_level"]), _cell(accel[0], 3), _cell(accel[1], 3),
            _cell(accel[2], 3), _cell(values["status_age_ms"]), driver.speed, driver.steer, driver.gear, pwm,
            f"{values['steer_target_deg']:.1f}", values["brake"],
            values["stop_mm"], values["event"], values["note"]] + cells)
        self.rows += 1
        self.last_readings = readings
        self.last_frames = frames
        self.events, self.notes = [], []
        self.tick_times.append(now)
        while self.tick_times and now - self.tick_times[0] > RATE_WINDOW_S:
            self.tick_times.popleft()
        if values["event"] or self.rows % LIVE_EVERY == 1:
            # The page gets the frame as one nested list rather than 64 keys;
            # it only shows the nearest cell, and the CSV is the full record.
            self._publish({"type": "row", **values, "front_frame": frame})

    def stop(self):
        """Close the session file, making sure it's on disk. A session that
        never got a row is deleted."""
        if not self.active:
            return
        name, rows = self.name, self.rows
        path = os.path.join(self.data_dir, name)
        try:
            self.file.flush()
            os.fsync(self.file.fileno())
        finally:
            self.file.close()
            self.file = self.writer = None
        if rows == 0:
            os.remove(path)
            print(f"Recording data/{name}: no rows; deleted.")
        else:
            print(f"Recording data/{name}: {rows} rows, "
                  f"{time.monotonic() - self.started:.1f} s.")
        self._publish({"type": "stop", "file": name, "rows": rows})

    def status(self):
        """The open session, for the page, or None."""
        if not self.active:
            return None
        span = (self.tick_times[-1] - self.tick_times[0]
                if len(self.tick_times) > 1 else 0)
        return {"file": self.name, "rows": self.rows,
                "elapsed_s": round(time.monotonic() - self.started, 1),
                "rate_hz": round((len(self.tick_times) - 1) / span, 1) if span else None}

    def _publish(self, msg):
        if self.publish is not None:
            self.publish(msg)


def list_sessions(data_dir=DATA_DIR, active=None):
    """The recorded session files, newest first: name, size, rows, length."""
    out = []
    try:
        names = [n for n in os.listdir(data_dir) if FILE_RE.match(n)]
    except FileNotFoundError:
        return out
    for name in sorted(names, reverse=True):
        path = os.path.join(data_dir, name)
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            continue
        lines = data.rstrip(b"\n").split(b"\n")
        rows = max(0, len(lines) - 1)
        duration = None
        if rows:
            try:
                duration = float(lines[-1].split(b",")[1])
            except (IndexError, ValueError):
                pass
        out.append({"file": name, "bytes": len(data), "rows": rows,
                    "duration_s": duration, "recording": name == active})
    return out


def session_path(name, data_dir=DATA_DIR):
    """The path of a session file by name, or None if it isn't one."""
    if not FILE_RE.match(name or ""):
        return None
    path = os.path.join(data_dir, name)
    return path if os.path.isfile(path) else None
