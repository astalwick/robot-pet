# A six-axis arm for robo-pet

**Recommendation · 15 December 2026**

Build a custom arm in CAD Studio with **375 mm of reach, a 2:1 belt-driven shoulder and seven Feetech servos**. Design for a 100 g floor pickup with the wheels stopped. Budget **$806–1,006 CAD** for the complete build, including one spare. Spend **$245–290** on the first order.

The strongest reason to build this version is what happens when the arm reaches straight out. By my estimate, a direct-drive STS3250 would use its entire rated shoulder torque just holding a 100 g object there. A modest reduction brings that down to about 60%. The extra pulley and belt buy room to accelerate, cope with heavier prints and hold a pose while the robot decides what to do next.

The first milestone is a repeatable pickup, a short hold and a return to a supported resting position. A 250 g pickup close to the chassis is a stretch goal. Payload, reach and duty cycle are design assumptions until measured.

## Where the money goes

Each of the six joints positions or orients the tool. A seventh actuator closes the fingers. Use the 12 V TTL versions throughout.

| Joint | Actuator | Mechanical choice |
|---|---|---|
| Base yaw | STS3235 | A wide bearing carries the overturning load. Small angular errors here move the whole arm. |
| Shoulder pitch | STS3250 | Mount the motor on the rotating base. Drive a supported shaft through a 2:1 timing belt. |
| Elbow pitch | STS3250 | Direct drive with an opposite-side bearing. Keep space for a substantial fork. |
| Wrist yaw | STS3235 | Keep the jaws aligned during a side approach. |
| Wrist pitch | STS3235 | Control the approach angle while carrying the gripper. |
| Tool roll | STS3215 | A lighter motor here reduces the load on both lift joints. |
| Gripper | STS3215 | Drive linked fingers with replaceable TPU pads. Limit closing effort during testing. |

### Why mix the servos?

| 12 V model | Mass | Rated torque | Stall torque | Backlash in one bench test |
|---|---:|---:|---:|---:|
| [ST-3215-C018](https://ftservo.github.io/ftservo-wiki/en/products/models/st-3215-c018/main/) | 55 g | 10 kgf·cm | 30 kgf·cm | 0.769° |
| [ST-3235-C001](https://ftservo.github.io/ftservo-wiki/products/models/st-3235-c001/main/) | 70.5 g | 10 kgf·cm | 30 kgf·cm | 0.439° |
| [ST-3250-C001](https://ftservo.github.io/ftservo-wiki/products/models/st-3250-c001/main/) | 74.5 g | 16 kgf·cm | 50 kgf·cm | 0.278° |

[Robonine's bench comparison](https://robonine.com/smart-serial-servo-motor-comparison-robotics/) measured individual samples. At 375 mm, the reported STS3215 and STS3235 base play corresponds to roughly 5.0 mm and 2.9 mm of sideways motion. That makes the base a good place to spend another $30–55. At the gripper, the same upgrade adds 15.5 g at almost maximum leverage and gives no extra rated torque.

Using two STS3215s at the tip saves **31 g and about $63–113** compared with fitting STS3235s there. That pays for most or all of the shoulder transmission. The [published arm comparison](https://robonine.com/so-arm101-vs-so-arm102-bench-test/) makes a similar case for lighter end joints. All link geometry, mounts and prints here would be our own.

The cheaper [seven-STS3215 concept](docs/ideas/arm.md) remains viable at roughly $550. Its 3:1 shoulder could deliver about 25.5 kgf·cm under the same efficiency assumption used below. The premium buys a stronger elbow, less measured base play and about 180° of theoretical shoulder travel instead of 120°. If the first prototype shows that the cheaper servo meets the positioning target, the wrist is where I'd save money first.

## Check the shoulder before committing to the arm

Start the CAD model with 130 mm from shoulder to elbow, 120 mm from elbow to wrist and 125 mm from wrist to grip point. Measure reach from the shoulder axis. The bumper, shoulder height and jaw angle all reduce usable floor reach.

The table models a straight, horizontal arm. Distances are estimated centres of mass from the shoulder. The shoulder motor stays on the base. Replace these estimates with CAD mass properties and weighed prints as soon as possible.

| Moving component | Mass | Distance | Shoulder moment |
|---|---:|---:|---:|
| Elbow motor | 74.5 g | 13 cm | 0.97 kgf·cm |
| Four wrist and gripper motors | 251 g | 28.7 cm | 7.20 kgf·cm |
| Upper arm and forearm shells | 90 g | 12.5 cm | 1.13 kgf·cm |
| Wrist housing and fingers | 80 g | 32 cm | 2.56 kgf·cm |
| Moving hardware and cables | 40 g | 15.5 cm | 0.62 kgf·cm |
| **Empty arm** | **535.5 g** | | **12.48 kgf·cm** |

A 437 mm arm with a 440 g moving-mass budget looks attractive until the parts are weighed. With four STS3235s at the tip and an STS3250 at the elbow, only **83.5 g** remains for every moving print, fastener, bearing and cable. I'd require a weighed prototype before relying on that estimate.

### What the reduction buys

At 12 V, assume 85% transmission efficiency. The estimated output is 16 × 2 × 0.85 = **27.2 kgf·cm**. Each additional 100 g at 375 mm costs 3.75 kgf·cm.

| Full-extension load | Shoulder moment | Direct STS3250 | Geared STS3250 |
|---|---:|---:|---:|
| Empty | 12.48 kgf·cm | 78% of rating | 46% |
| 100 g | 16.23 kgf·cm | 101% | 60% |
| 250 g | 21.85 kgf·cm | 137% | 80% |
| 500 g | 31.23 kgf·cm | 195% | 115% |

These are static estimates at 12 V. Acceleration, friction, battery sag and heating reduce the available margin. The same bench comparison recorded a 25 °C rise in the STS3250 over two minutes at 35 kgf·cm, well above its rating. That test is a reason to measure temperature during our own duty cycle. It cannot predict how hot this shoulder will get.

Start with a 20-tooth driver and 40-tooth driven pulley. One motor revolution gives half a shoulder turn and halves the motor's contribution to angular play. Belt stretch, hub slip and printed-part flex remain invisible to the servo encoder. Measure the fingertip when approaching the same pose from both directions. Check belt capacity, pulley engagement, shaft support and adjustment space before buying the transmission.

## Parts budget

CAD before tax, shipping and duty. The premium servo and adapter ranges use the supplied retail comparison at 1.43 CAD per USD. Confirm exact variants and delivered prices at checkout. Mechanical and electrical rows are allowances.

| Part | Qty | CAD subtotal |
|---|---:|---:|
| [Feetech STS3250](https://shop.babsco.com/products/feetech-sts3250-50kg-heavy-duty-double-shaft-smart-servo-12v) | 2 | $215–255 |
| Feetech STS3235 | 3 | $207–282 |
| [Feetech STS3215, 12 V](https://ca.robotshop.com/products/feetech-12v-30kgcm-magnetic-encoding-servo-sts3215) | 2 | ~$75 |
| Spare STS3235, optional | 1 | $70–95 |
| [Waveshare Bus Servo Adapter (A)](https://docs.waveshare.com/Bus_Servo_Adapter_A), two-pack | 1 | $29 |
| Shoulder pulleys, belt, steel shafts, clamping hubs and collars | 1 set | $50–70 |
| Base bearing, joint bearings, horns, mounting plate, fasteners and inserts | 1 set | $60–80 |
| Arm switch, branch protection, distribution, servo leads, USB cable and connectors | 1 set | $40–60 |
| PETG, final link material and TPU pads | 1 set | $60 |
| **Installed parts** | | **$736–911** |
| **Including spare** | | **$806–1,006** |

Only one adapter is needed. The first order counts toward the total. Allow another $50–100 if a current-limited bench supply is needed. A replacement battery, regulated arm supply or main wiring upgrade would be extra. Price those after measuring the load.

## Make it fit robo-pet

Use the [measured chassis](docs/robot%20dimensions.md) in CAD Studio. The frame is 272 × 240 mm, the drive axle is only 24 mm behind its front edge, and the lidar scans 123 mm above the deck. The hardest pose to package may be the one the robot spends most of its time in, driving with the arm folded.

1. **Mock up the workspace.** Start just behind the axle, offset from the camera mast. Sweep the real servo envelopes, connectors and cable loops through a floor pick, a carry pose and a folded pose. Shorten the links if those poses still work. Check camera, lidar, bumper and ToF clearance.
2. **Measure tipping margin.** With the arm parked, weigh the rear caster and measure its contact distance behind the axle. Multiply the two for the available forward restoring moment. Compare that with the change in arm moment from parked to extended, including the object. Check sideways reaches about each wheel-to-caster edge too. Keep the wheels stopped during manipulation until tested.
3. **Print the load path first.** On the X2D, prototype the shoulder fork, bearing seats, ribbed links and cradle in PETG. Use metal shafts and a bolted deck backing plate. Support the pulley shafts on bearings so belt tension stays off the servo spline. Test for creep and flex before spending money on stiffer filament.
4. **Give the arm a bed.** The folded arm should rest on a cradle with the servos unpowered. That saves battery, keeps the lidar clear and takes sustained bending load off the prints.

## Power and Pi control

Keep the Pi 5 on its USB-C bank. Plan to share the existing 3S motor LiPo through a separately fused, independently switched arm branch. Test on a current-limited 12 V supply first.

```text
3S LiPo → main fuse → manual master ┬→ existing MOSFET → RoboClaw → wheels
                                   └→ arm fuse → arm cutoff → servo distribution

USB-C bank → Pi 5 → USB → Waveshare adapter → TTL data and signal ground
```

- **Voltage is the open purchasing question.** Both Feetech C001 pages linked above show 9–12.6 V in the summary and 6–12 V in the detailed table. A charged 3S pack reaches 12.6 V. Confirm the exact variants with Feetech and check braking transients before connecting directly. If necessary, use a buck-boost supply sized for measured peaks with suitable transient protection.
- **Measure before choosing the fuse.** Feed the high-load joints separately. Keep aggregate arm current out of the adapter and small daisy-chain connectors. Check the installed main fuse, switch and wiring against combined drive and arm loads. Choose branch protection for the wiring and connectors. A second switch alone adds no capacity to the shared path.
- **Preserve low-battery protection.** [robot-battery](src/robot_battery.py) gets pack voltage through the RoboClaw. With the drive branch off, that reading goes away. Initially require fresh pack telemetry and drive power for arm enable. Park before normal sleep, then disable the arm. A hard cutoff can still drop the arm or object, so keep the fall area clear.
- **Start control simply.** Assign servo IDs one at a time over USB. Verify direction, limits, feedback and slow synchronized moves on the Pi. Use measured joint positions for ROS 2, applying the shoulder ratio and calibrated zero. Add the arm to the robot model once the geometry is stable.

## What to buy first and when to continue

**First order · $245–290 CAD.** Buy one of each servo and the adapter pack. Use these parts in the final arm. Wait on the spare and remaining motors.

1. Compare backlash, noise and low-speed motion with the same lever on each servo. If the STS3215 performs well enough at the wrist, keep the savings.
2. Build the geared shoulder and a dummy link. A total suspended mass of about 433 g at 375 mm reproduces the 100 g pickup's static shoulder moment. Subtract the test link's own moment when choosing the weight. This fixture tests torque, not the full arm's inertia.
3. Run repeated slow lifts and holds over a padded surface. Log current, minimum voltage, temperature, droop and return error. Repeat at the lowest expected working voltage. If temperature keeps climbing or the shoulder drifts, shorten the reach or add counterbalance before buying more motors.
4. Mock up the folded arm and extended load on the chassis. Verify caster loading and sensor visibility. As an initial acceptance test, aim for ten consecutive 100 g picks with a five-second hold, no wheel or caster lift, and no more than 5 mm of spread at the grip point when returning to the same pose. Order the remaining parts once the shoulder can repeat the intended cycle and the chassis can support it.

The decision worth making now is a **$245–290 actuator trial**. The full build earns its budget when the shoulder can hold the load, the gripper can reach the floor and the robot can still see where it is going.
