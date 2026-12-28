#!/home/sanyaarora/SelfDrivingMercedes/venv/bin/python
"""Print live readings from the 8x8 distance sensor (DFRobot SEN0628: VL53L7CX
+ RP2040) connected to the Pi by USB, to check the sensor and its wiring.

The sensor streams about 15 frames a second by itself, each as 8 lines:
    y0:8,11,4000,4000,4000,4000,4000,5,
Every frame is read, so what's printed is never old, but only --hz of them a
second are printed. Distances are in mm:
      --   invalid reading (the sensor sends 4000), e.g. nothing in range
     12*   below the sensor's 20 mm minimum: something is on or at the lens

Doesn't touch the car or DriveServer. Only one program should read the port
at a time.

Run on the Pi:  ./matrix-sensor-test.py [--hz 10] [--scroll] [--raw]
                (Ctrl+C to stop)
"""
import argparse
import glob
import re
import sys
import time

import serial

PORT_GLOB = "/dev/serial/by-id/usb-Raspberry_Pi_Pico_*"  # stable, unlike ttyACM0
BAUD = 115200
SIZE = 8
INVALID_MM = 4000
MIN_MM = 20
SILENT_S = 1.0          # warn when no complete frame arrives for this long
ROW_RE = re.compile(r"^y([0-7]):((?:\d+,){7}\d+),?$")


def find_port():
    ports = sorted(glob.glob(PORT_GLOB)) or sorted(glob.glob("/dev/ttyACM*"))
    return ports[0] if ports else None


def cell(mm, raw):
    if raw:
        return f"{mm:>5} "
    if mm >= INVALID_MM:
        return "   -- "
    return f"{mm:>5}{'*' if mm < MIN_MM else ' '}"


def show(frame, count, fps, bad, args):
    values = [mm for row in frame for mm in row]
    valid = [mm for mm in values if MIN_MM <= mm < INVALID_MM]
    close = sum(mm < MIN_MM for mm in values)
    lines = [f"frame {count}   sensor {fps:.1f} frames/s   bad lines {bad}",
             "      " + "".join(f"{f'x{x}':>5} " for x in range(SIZE))]
    lines += [f"  y{y}  " + "".join(cell(mm, args.raw) for mm in row)
              for y, row in enumerate(frame)]
    lines.append(f"nearest {f'{min(valid)} mm' if valid else '--'}   valid {len(valid)}"
                 f"   invalid {len(values) - len(valid) - close}   under {MIN_MM} mm {close}")
    if args.scroll:
        print("\n".join(lines) + "\n", flush=True)
    else:                                   # redraw from the top left
        print("\x1b[H" + "".join(f"{line}\x1b[K\n" for line in lines) + "\x1b[J",
              end="", flush=True)


def stream(port, args):
    """Read and print frames until the port fails (raises SerialException)."""
    with serial.Serial(port, BAUD, timeout=0.25) as ser:
        ser.reset_input_buffer()
        ser.read_until(b"\n")               # probably joined mid-line
        rows, buf = [], b""
        count = bad = 0
        fps, last_frame = 0.0, None
        next_print = last_ok = time.monotonic()
        while True:
            buf += ser.read_until(b"\n")
            now = time.monotonic()
            if now - last_ok >= SILENT_S:
                print(f"No complete frame for {SILENT_S:.0f} s "
                      f"(bad lines so far: {bad})", flush=True)
                last_ok = now
            if not buf.endswith(b"\n"):
                continue                    # timed out part-way: keep the piece
            line, buf = buf.decode("ascii", "replace").strip(), b""
            match = ROW_RE.match(line)
            if not match:
                bad += bool(line)
                rows = []
                continue
            y = int(match[1])
            if y == 0:
                rows = []
            if y != len(rows):              # joined mid-frame, or lost a row
                rows = []
                continue
            rows.append([int(v) for v in match[2].split(",")])
            if len(rows) < SIZE:
                continue
            frame, rows = rows, []
            count += 1
            if last_frame is not None:
                rate = 1 / max(now - last_frame, 1e-3)
                fps = rate if not fps else 0.95 * fps + 0.05 * rate
            last_frame = last_ok = now
            if now >= next_print:
                show(frame, count, fps, bad, args)
                # Step the schedule, so the average is --hz even though frames
                # arrive at 15 Hz; don't try to catch up after a gap.
                next_print = max(next_print + 1 / args.hz, now - 1 / args.hz)


def main():
    ap = argparse.ArgumentParser(description="Print the 8x8 distance sensor's readings.")
    ap.add_argument("--port", help="serial port (default: find it)")
    ap.add_argument("--hz", type=float, default=10.0,
                    help="matrices to print per second (default 10; the sensor sends ~15)")
    ap.add_argument("--scroll", action="store_true",
                    help="print one below the other instead of redrawing in place")
    ap.add_argument("--raw", action="store_true",
                    help="print the numbers exactly as sent, including 4000")
    args = ap.parse_args()
    if args.hz <= 0:
        ap.error("--hz must be above 0")
    args.scroll = args.scroll or not sys.stdout.isatty()

    while True:
        port = args.port or find_port()
        if port is None:
            print("Sensor not found on USB; retrying...", flush=True)
        else:
            if not args.scroll:
                print("\x1b[2J\x1b[H", end="")
            print(f"Reading {port} (Ctrl+C to stop)", flush=True)
            try:
                stream(port, args)
            except (serial.SerialException, OSError) as e:
                print(f"Lost the sensor: {e}; retrying...", flush=True)
        time.sleep(1.0)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
