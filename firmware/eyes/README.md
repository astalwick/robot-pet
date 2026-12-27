# Bloop's eyes

Two round screens, one ESP32-S3, twenty expressions. Every expression has its own way of idling,
and each one flows into the next.

## Try it on the Mac

    brew install sdl2
    make

The eyes wake up as it opens. Click an expression to flow into it. Drag the sliders to tune it. **Copy** puts the
tuned expression on the clipboard as a row to paste into `src/expressions.cpp`. Slider changes are lost when the
viewer closes. **Fall asleep** switches the eyes off, and **Wake up** switches them back on.

If the ESP32 is plugged in, it changes expression along with the viewer. Close the viewer before `make flash`,
as they share the same port.

## Put it on the ESP32

Wire up two Waveshare 1.28" round LCDs (GC9A01), with the flat tab on their edge pointing down. There are two boards
to choose from: a Seeed XIAO ESP32S3 that goes in the head, and an ESP32-S3-DevKitC-1 for the breadboard.

| Screen pin | XIAO left eye | XIAO right eye | DevKitC left eye | DevKitC right eye |
|------------|---------------|----------------|------------------|-------------------|
| VCC        | 3V3           | 3V3            | 3V3              | 3V3               |
| GND        | GND           | GND            | GND              | GND               |
| DIN        | D0            | D10            | 9                | 4                 |
| CLK        | D1            | D9             | 10               | 5                 |
| CS         | D2            | D8             | 11               | 6                 |
| DC         | D3            | D7             | 12               | 7                 |
| RST        | D4            | D4             | 13               | 15                |
| BL         | D5            | D5             | 14               | 16                |

Left means the robot's left, which is on your right when it faces you.

Plug the board in with a USB cable that carries data (on the DevKitC, use the port marked UART), then:

    make flash                  # XIAO
    make flash BOARD=devkitc

Once the XIAO is in Bloop's head, plugged into the Pi, update it from the Mac over the network:

    make flash-robot

This builds the firmware here, copies it to the Pi and flashes it from there. The eyes restart with the new version.

Building needs [uv](https://docs.astral.sh/uv/). Once it's running, type an expression's name to change to it,
or `look 0.5 -0.2` to look somewhere: x goes from -1 to 1 (right on the screen), y from -1 to 1 (down).

The eyes wake up when they get power. `sleep` makes them doze off and switches the screens off, and `wake` wakes
them again. An expression sent while they sleep shows once they're awake.

If the eyes come out yellow instead of cyan, red and blue are swapped.

## Where things are

- `src/expressions.cpp`: what each expression looks like and how it idles. Tune here.
- `src/face.cpp`: movement, meaning springs, blinks, glances and gestures.
- `src/draw_eye.cpp`: turns one eye into pixels.
- `src/main.cpp`: the ESP32 program.
- `viewer/viewer.cpp`: the Mac viewer.
