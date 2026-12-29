# Self-Driving Mercedes

<img width="512" height="289" alt="FullCarPicture" src="https://github.com/user-attachments/assets/a09e6237-1174-4de6-a0fb-83b8f9404a5e" />

This self-driving Mercedes handles obstacle avoidance and collision detection.
The car is powered by A **BuWizz 3.0 Pro**, which is a brick that powers and controls
the car's drive and steering motors using Bluetooth. A **Raspberry Pi** rides on the
car and reads its two distance sensors. Built on a LEGO platform, this Mercedes has
several custom aftermarket mods to accommodate the motors and their connections to
the steering and drivetrain.

The car now has **two** distance sensors, one at each end:

| | Sensor | What it does |
|---|---|---|
| **Front** | **8x8 matrix ToF** (DFRobot SEN0628: VL53L7CX + RP2040), over USB | 64 distances at once in a 60° cone, so the car sees the *shape* of what is ahead, not just how far |
| **Back** | **VL53L0X**, over I²C | One distance behind the car, for reversing and collision detection |

The VL53L0X used to be the *front* sensor, and it is the one all the early parts of
this project were built around. When the 8x8 matrix arrived it took over the front of
the car, and the VL53L0X moved to the back.

`DriveCar.py` is the program that runs the car. When started, the car calibrates its steering to find
the center point between mechanical end stops. Then, using that calibration, the car cruises forward in a straight
line. As the car moves, the VL53L0X is read at 20Hz. When there is an obstacle within a specified range, the car backs up and then turns in a
random direction, which allows it to avoid the obstacle. The same logic is applied when the
drive motor stalls, indicating a collision.

Driving **by hand** from the web page now uses both: the car won't drive forward into
something the matrix sees, and won't reverse into something the VL53L0X sees. Each
sensor only guards the way it faces, so a wall in front never stops you backing away
from it (see [Safety stops](#safety-stops)).

**The autonomous mission is still the old wiring.** `DriveCar.py` and
`car_control.drive_session` read the VL53L0X as though it were looking ahead, which it
no longer is, so a `--duration` run still reverses and turns when the sensor at the
*back* sees something. Rewiring the mission to drive off the matrix is the next job.

```
Raspberry Pi Zero 2 W (on the car)
   ├── USB ───────────► 8x8 matrix ToF sensor (front, SEN0628)
   ├── I²C ───────────► VL53L0X distance sensor (back)
   └── Bluetooth LE ──► BuWizz 3.0 Pro ──► XL drive motor + L steering motor
```

Click [here](https://youtu.be/4X625ZH-nY0) to see a video.

---

## Repository layout

| File | What it is |
|---|---|
| `DriveCar.py` | Main program: Controlled through Bluetooth, steering calibration, obstacle avoidance |
| `DriveServer.py` | Web server: starts the same obstacle-avoidance run over HTTP (`POST /run`, `POST /recenter`), and drives the car by hand from the web page |
| `car_control.py` | Shared library used by `DriveCar.py` and `DriveServer.py` |
| `manual_control.py` | Remote-control driving for `DriveServer.py`: speed and steering levels, safety stops |
| `telemetry.py` | Writes `telemetry.log`: every control-pad command (CONTROL) and what the car actually did (STATUS: speed, steering, both sensors) |
| `recorder.py` | Writes `data/*.csv`: one row per tick of a hand-driven session, for training |
| `matrix_sensor.py` | Reads the front 8x8 matrix sensor (DFRobot SEN0628) over USB, for the page, the telemetry log and the recordings |
| `web/index.html` | Web page served by `DriveServer.py` at `/`: remote-control buttons, live telemetry, the front 8x8 distance matrix, and the server log or telemetry log |
| `sensor-test.py` | Continuously getting VL53L0X (back sensor) distance readings |
| `matrix-sensor-test.py` | The same for the front 8x8 matrix: prints the live grid, to check the sensor and its USB connection |
| `steer_cal.json` | Steering calibration |
| `requirements.txt` | Python packages to install into the venv |
| `restart.sh` | Starts (or restarts) `DriveServer.py` in the background on the Pi; also run at boot |

### Setup

On the Raspberry Pi, create the virtual environment inside the project folder:

```bash
cd ~/SelfDrivingMercedes
sudo apt install python3-lgpio python3-rpi-lgpio python3-libgpiod   # usually preinstalled on Raspberry Pi OS
python3 -m venv --system-site-packages venv
source venv/bin/activate
pip install -r requirements.txt
```

`--system-site-packages` is required: the sensor library talks to the Pi's GPIO
through the Debian `python3-*gpio` packages installed by `apt`, which a plain venv
can't see. A venv also can't be moved or renamed once created (its scripts store
their absolute path), so if the folder moves, delete `venv/` and run these steps again.

On a laptop the same steps work without the `apt` line; the sensor library is
skipped and the car uses stall detection only.

### Running it

On the Raspberry Pi, use command-line arguments to run a specific file:

```bash
cd ~/SelfDrivingMercedes           # wherever the code lives on the Pi
source venv/bin/activate           # the venv with bleak + the sensor libs
sudo hciconfig hci0 up             # only if the Bluetooth adapter is "DOWN"
python3 DriveCar.py --duration 60  # 60-second obstacle-avoidance run
```

Useful command-line arguments:

| Flag | Effect |
|---|---|
| `--duration SECONDS` | How long to drive (default 120 s = 2 min) |
| `--sensor-mm MM` | Distance that triggers avoidance (default 250 mm) |
| `--recalibrate` | Re-run the full steering calibration and exit |

To drive the car from a browser instead, run the web server with `restart.sh`. It stops the
server if it's already running, then starts it in the background, logging to `server.log`;
the page is at `http://<pi-address>:8000/`. To start it whenever the Pi boots, add this
line with `crontab -e`:

```
@reboot /home/sanyaarora/SelfDrivingMercedes/restart.sh
```

---

## LEGO Modifications

I have added three main things to this LEGO Technic car:

- **Drive motor** — A LEGO **XL PoweredUp motor** that controls the movement of the car
- **Steering motor** — A LEGO **L PoweredUp motor** that controls the sterring
- **Electronics platform** — Mounting points for the **BuWizz brick**, the
  **Raspberry Pi**, and a laser distance sensor at **each end** of the car: the
  8x8 matrix facing forwards and the VL53L0X facing back
  
One important thing about the steering motors is that it does **not** connect 1:1 to the
wheel. The motor has to turn approximately 6 degrees for every degree the wheels move,
yielding a **6:1 ratio**. This is important because the motor's encoder measures the motor's
shaft, not the wheels, which is a big distinction when it comes to the software.

---

## BuWizz vs. other smart bricks

I chose the **BuWizz 3.0 Pro** over other smart-brick options because of what this project
needed:

- **PoweredUp motor support with encoders.** The BuWizz reads each PoweredUp
  motor's built-in rotation encoder and reports position/velocity back over
  Bluetooth. This is what makes closed-loop steering (drive to a specific angle)
  and stall-based obstacle detection possible at all.
- **On-board position/speed servo control.** The brick has a built-in PID
  controller per port, so I can command "steer to X degrees" and the brick
  holds it at that specific degree.
- **A documented BLE API.** This allows me to use Python to control the BuWizz using `bleak`.
- **Plenty of current** for the drive and steering motors.

---

## Steering and driving

Both motors are plugged into separate BuWizz PowerUp ports, and they are driven in completely
different ways:

| | Drive motor (XL) | Steering motor (L) |
|---|---|---|
| Port | PU port 1 | PU port 2 |
| Mode | Simple PWM (speed) | **Position servo** (angle) |
| Command | "go this fast" | "go to this angle" |

Everything talks to the brick using Bluetooth LE with the [`bleak`](https://github.com/hbldh/bleak)
Python library, using the BuWizz 3.0 command set.

---

## Steering with degrees and calibration

The steering motor runs in the Buwizz's **position-servo mode**, and you can give it
a specific angle in degrees, and its internal PID (Proportional Integral Derivative) drives
the wheels there and holds.
Two things to consider:

1. **The angle is in *motor* degrees, not wheel degrees.** Because of the ~6:1
   steering gearing, "45 degrees" at the motor is only ~7-8 degrees at the  wheels. The
   encoder can only see the motor shaft.
2. **The encoder's zero is arbitrary each session** — it resets when the motor
   powers up, so the same "0 degrees" doesn't mean "wheels straight" from run to run.

At the beginning, the car has to **calibrate its own steering** so it knows which direction
is straight. The calibration works by:

- Running the servo to each mechanical end stop (all the way left and all the way right)
- Using the two end stops, it records the **center** (midpoint between the two) and the
  **half-lock span** (how far full lock is from center, in motor degrees, which is about
  +/-137 degrees on this car).

The steering motor also reports an **absolute angle** (-180 to 179 degrees) that does *not*
reset at power-up. Because the whole steering range is less than one full turn of the
motor, each absolute angle matches exactly one steering position. So the calibration also
saves the center's absolute angle in `steer_cal.json`, and after that the car finds
straight-ahead just by reading the motor, without driving the wheels into the end stops.
The full calibration only runs again when there's no saved center, when the reading
doesn't make sense, or when you ask for it (`POST /recenter`, the page's **Recenter
steering** button, or `DriveCar.py --recalibrate`).

Straight-ahead isn't exactly halfway between the end stops on this car, so it has a
**trim**: the page's trim buttons (or `POST /trim`) nudge straight-ahead left or right
while you watch the wheels, and the setting is saved, so it survives restarts and
recalibration.

---

## Back sensor: the VL53L0X

<img width="403" height="227" alt="DistanceSensor" src="https://github.com/user-attachments/assets/878e1417-0608-4d66-b931-889980dd6d92" />

The **VL53L0X laser distance sensor** is a small chip that measures distance by timing a reflected
infrared laser pulse. It reads around **5 cm when something is touching it**, and its maximum distance is around **80 cm**.
It is now mounted on the **back** of the car, where it watches what is behind. Driving
by hand, it is what stops the car reversing into something (see
[Safety stops](#safety-stops)).

A mission is the exception. In `DriveCar.py` the sensor is read every control tick
while driving *forward*, and if it sees an obstacle within **`SENSOR_TRIGGER_MM`**
(default **250 mm** ≈ 25 cm) the car triggers the *same* reverse-and-turn recovery as a
physical hit, but **before** actually touching the obstacle. That logic was written
when this was the front sensor and hasn't been rewired, so during a mission it now
reacts to what is *behind* the car.

`sensor-test.py` is a standalone script that prints the live distance, which was useful
to test if the sensor was working correctly (all the hardware was correctly in place).

---

## Front sensor: the 8x8 matrix

The front of the car carries a **DFRobot SEN0628**: a **VL53L7CX** time-of-flight
matrix with an **RP2040** doing the ranging on the sensor board itself. Instead of one
distance it returns **64**, an 8x8 grid across a **60° cone**, from **20 mm to 3.5 m**.
That is the point of it: a single distance can only say "something is 40 cm away", while
a grid says *where* in front of the car it is -- low and to the left, dead ahead, or
spread right across the width.

It connects to the Pi over **USB** rather than I²C, appearing as a USB serial port
(`/dev/ttyACM0`, or the stable `/dev/serial/by-id/usb-Raspberry_Pi_Pico_*` symlink --
the RP2040 identifies itself as a Pico). It streams frames on its own at about **15 a
second**, each as eight lines of text:

```
y0:8,11,4000,4000,4000,4000,4000,5,
...
y7:623,604,598,4000,4000,611,630,642,
```

Distances are in mm. **4000** means the sensor could not measure that cell -- usually
nothing within range, sometimes a surface too dark or at too shallow an angle to return
the pulse. A value below **20 mm** means something is on the lens.

`matrix_sensor.py` reads that stream in a background thread and keeps the newest frame,
so the server never waits on the serial port. It also re-finds the port by itself, which
matters because a USB device can be unplugged, or the Pi can finish booting before the
sensor enumerates. The frame is turned the right way up once, there (`FLIP_X` / `FLIP_Y`),
so the web page, `telemetry.log` and the session CSVs all agree on which cell is which:
**row 0 is the top, column 0 is the car's left**.

`matrix-sensor-test.py` prints the live grid in the terminal, the same way
`sensor-test.py` does for the VL53L0X. Only one program can hold the serial port, so it
can't run while `DriveServer.py` is running.

One gotcha worth writing down: the Pi Zero 2 W has **two** micro-USB sockets, and only
the middle one (next to the mini-HDMI) carries data -- the one on the corner is `PWR IN`
and is power only. Both feed the same 5 V rail, so a sensor plugged into the wrong one
lights up and looks perfectly alive while being completely invisible to the Pi. A
charge-only cable does the same thing. The giveaway is **silence** in `dmesg`: a cable or
power fault normally logs a *failed* enumeration, so nothing at all means the data lines
aren't reaching the SoC.

---

## Safety stops

While driving by hand, a loop 20 times a second checks whether the car should be
moving the way it is, and drops the throttle to 0 (which also brakes the drive) if it
shouldn't. There is **one obstacle stop per end of the car**, and each looks only the
way the car is actually being driven -- a wall ahead is no reason not to reverse away
from it:

| Stop | Watches | Fires when |
|---|---|---|
| **Front** | the 8x8 matrix | driving forward and the nearest measured cell is inside the stop distance |
| **Back** | the VL53L0X | reversing and it reads inside the stop distance |
| **Sensor down** | both | the sensor for the way the car is being driven is missing or has gone quiet -- *that direction only*, so with the matrix unplugged the car can still reverse |
| **Dead-man** | the page | nothing heard from the controlling page for a second |
| **Stall** | the drive motor | power on but the motor not turning, i.e. the car is already pushing against something |

The stop distance isn't fixed: it grows with how fast the car is actually going, from
**200 mm** at a crawl to **350 mm** at full speed, because a faster car covers more
ground between readings and coasts further after the brake. Both ends use the same
figure -- the physics doesn't care which way the car is pointed.

The front stop uses the **nearest** of the 64 cells, wherever it is in the grid, and
the log says which cell it was (`front sensor 120 mm at r4c3`). That works because the
sensor is aimed so the floor stays out of its view: sampling 45 frames of an empty room
gave no reading under 400 mm at all, so a single close cell is real. If it is ever
re-aimed low enough to see the floor, this is the thing that would need a
region-of-interest.

Steering is never blocked by any of this, and none of it applies to a mission, which
still runs the old single-sensor logic.

---

## What gets logged

Both sensors go into both logs, so a run can be read back afterwards:

| Where | What |
|---|---|
| `telemetry.log` | Human-readable events. `BACK` is the VL53L0X's single distance (5 a second while moving). `FRONT` is the matrix: the nearest cell and where it is, then all 64 values, a row at a time split by `\|` (twice a second while moving, every 5 s while parked) |
| `data/*.csv` | Machine-readable, one row per tick of the driver loop (20 a second) while driving by hand. `back_mm` and `front_nearest_mm` summarise the two sensors, and `front_r0c0` ... `front_r7c7` hold all 64 cells, so each row is the whole picture the car had on that tick |
| `server.log` | The server's console: the sensors coming up and going down, not their readings |

---

## Soldering

The distacne sensor is connected to the Raspberry Pi using fine wires. To complete the circuit
and all the connections, I had to solder the sensor to the head (containing pins for the wires to attach).
This was essential for the I²C to work

I tried hard to use XSHUT so that multiple sensors could be used on the same I²C bus. But either due to
bad soldering or a bad part, I couldn't get it to work.

---

## Raspberry Pi

<img width="403" height="227" alt="RaspberryPi" src="https://github.com/user-attachments/assets/dfd49956-c2ec-4539-bd1f-3f7fadb2f2b1" />


A **Raspberry Pi** rides on the car and is the actual "self-driving" computer. It
does two jobs at once:

- **Reads the distance sensor** over its I²C bus.
- **Controls the BuWizz** over Bluetooth LE, running `DriveCar.py`.

The only way to run the sensor-based avoidance script is to run it **on the Pi** because
the sensor is physically wired to the Pi's GPIO. I can still run the same script using my
laptop; however, the car will run using collision detections instead of obstacle avoidance.

---

## I²C

**I²C** is the two-wire bus (a data line **SDA** and a clock line **SCL**, plus
power and ground) that the Pi uses to talk to the distance sensor.

The VL53L0X sensor is wired to the Raspberry Pi's 40-pin header like this:

| VL53L0X pin | Raspberry Pi pin | Function |
|---|---|---|
| **VCC** / VIN | Pin 1 — **3.3 V** | Power |
| **GND** | Pin 6 — **GND** | Ground |
| **SDA** | Pin 3 — **GPIO2** | I²C data |
| **SCL** | Pin 5 — **GPIO3** | I²C clock |
| **XSHUT** | Pin 11 — **GPIO17** *(optional)* | Shutdown/enable — only needed to run more than one sensor |

With a single sensor, XSHUT can be left unconnected — the sensor comes up at its
default I²C address `0x29`.

I found pin 1 by probing the powered Raspberry Pi's header with a multimeter until the corner pin read 3.3V. I knew 3.3V was important because pin 1 is always defined as a 3.3V power pin on the Pi's layout.

---

## Future: sensors on the sides

The front and back are now covered, by the 8x8 matrix and the VL53L0X. What is still
missing is the **sides**, which is what makes a turn into a gap risky.

My first attempt at running several VL53L0X sensors on one I²C bus used **XSHUT** to
switch each sensor on and off in turn, so only one answered to the shared default
address at a time. That never worked -- either bad soldering or a bad part. The usual
fix is an **I²C multiplexer** (TCA9548A), which gives each sensor its own branch of the
bus so they can be read without any of that juggling.

The 8x8 matrix offers a second route: it has **four switchable I²C addresses**, so up
to four of them can share one bus with no multiplexer at all. More expensive per
sensor, but each one covers a 60° cone instead of a single point.

## Future: camera that detects my dog

Every time I test my self-driving car, my dog always runs away from it. I would like to try
and add a camera that uses an OpenCV model (compatible with this Raspberry Pi) to detect and
avoid my scared dog. Turns out using a VLM (Vision Language Model) is not possible on this
Raspberry Pi because of limited memory.

---

## References

- **Raspberry Pi Zero 2 W** — https://www.amazon.com/dp/B0DRRDJKDV?ref_=ppx_hzod_title_dt_b_fed_asin_title_1_1
- **VL53L0X distance sensor** (back) — https://www.amazon.com/dp/B0DP6893DS?ref_=ppx_hzod_title_dt_b_fed_asin_title_0_0&th=1
- **8x8 matrix ToF sensor** (front) — DFRobot SEN0628, VL53L7CX + RP2040:
  <https://www.dfrobot.com/product-2999.html>
- **LEGO model** — Otrans' *Mercedes-Benz G500 Professional Line — RC mod for Powered Up
  motors + LED light* (MOC-203945), published on Rebrickable:
  <https://rebrickable.com/mocs/MOC-203945/otrans/42177-mercedes-benz-g500-professional-line-rc-mod-for-powered-up-motors-led-light/#parts>
- **LEGO parts** — sourced from [BrickOwl](https://www.brickowl.com/) and
  [ToyPro](https://www.toypro.com/). Rebrickable offers an easy way to differentiate parts
  between multiple LEGO sets, so you know exactly what to buy.
- **BuWizz 3.0 Pro** — <https://buwizz.com/shop/buwizz-3-0-pro/>
