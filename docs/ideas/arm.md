# A custom six-axis arm for robo-pet

Concept and shopping estimate, 15 December 2026. Prices are Canadian dollars before shipping and tax. The first target is a slow pick with the wheels stopped, a 100 g object and about 320 mm from shoulder axis to fingertips. Reach is measured along the straight arm. Floor reach from the bumper will be shorter.

## Shopping list

| Qty | Part | CAD total |
|---:|---|---:|
| 7 | [Feetech STS3215, 12 V](https://ca.robotshop.com/products/feetech-12v-30kgcm-magnetic-encoding-servo-sts3215), $37.65 each. Confirm ST-3215-C018 before ordering. Listing showed restocking. | 263.55 |
| 1 | [Feetech FE-URT-1](https://ca.robotshop.com/products/fe-urt-1-usb-to-ttl-485-bus-programmer), USB to TTL servo bus | 20.34 |
| 1 each | GT2, 10 mm wide, 8 mm bore, [20 teeth](https://ca.robotshop.com/products/3d-printing-canada-usa-gt2-10-timing-belt-pulley-20t-inner-bore-8mm) and [60 teeth](https://ca.robotshop.com/products/3d-printing-canada-usa-3d-printing-canada-gt2-10-timing-belt-pulley-60t-inner-bore-8mm) | 18.90 |
| 6 | [608-2RS bearings](https://ca.robotshop.com/collections/bearings-3d-printers), 8 × 22 × 7 mm, two per shaft for base, shoulder input and shoulder output | 17.70 |
| 1 | Closed 2 mm pitch, 10 mm wide belt, length after CAD | 10–20 |
| 1 set | Three 8 mm steel shaft sections, collars, clamping hubs, matching servo horns and horn-to-shaft couplings. Check included horns. | 40–70 |
| 1 set | USB data cable, seven 3-pin servo leads of measured lengths, extensions and strain relief | 20–35 |
| 1 set | PETG, rubber jaw pads, M3 screws, inserts, washers, locknuts and small pivot hardware | 30–50 |
| 1 | Aluminum deck backing plate, through-bolts and spacers | 20–40 |
| 1 set | Arm branch fuse and holder, DC-rated cutoff, distribution wiring, connectors, voltage monitoring and transient protection | 45–80 |
| | **Estimated mobile build** | **485–615** |

The first four rows use listed prices. The rest are allowances. Add $50–100 if buying a current-limited bench supply. The mobile estimate assumes the existing battery and main wiring pass testing. It excludes a larger pack, a regulator and changes to the main power path.

## Draw the arm around the loads

Use base yaw, shoulder pitch, elbow pitch, wrist yaw, wrist pitch and tool roll. The seventh servo closes two linked fingers. Keep the shoulder motor on the rotating base. Start with 110 mm shoulder to elbow, 100 mm elbow to wrist and 110 mm for the wrist and jaws. Draw actual servo envelopes, plugs and bend radii first. The last 110 mm is the tightest packaging target.

[Feetech's model page](https://ftservo.github.io/ftservo-wiki/en/products/models/st-3215-c018/main/) links to drawings and integration notes. The [C018 spec sheet](https://manuals.plus/m/3f1dc84e470ac89cbd7b7244183fcc62b7f7a5345aa41a62120280a9b7b26f5e) gives 10 kgf·cm rated and 30 kgf·cm stall at 12 V. Use rated torque for the first pass.

| Assumed moving mass | Distance from shoulder | Horizontal moment |
|---|---:|---:|
| 320 g wrist and gripper including four servos | 24 cm | 7.68 kgf·cm |
| 60 g elbow servo | 11 cm | 0.66 kgf·cm |
| 100 g links, cables and hardware | 11 cm average | 1.10 kgf·cm |
| 100 g object | 32 cm | 3.20 kgf·cm |
| **Total** | | **12.64 kgf·cm** |

A direct shoulder is already over its rating. A 3:1 belt at an assumed 85% efficiency gives about 25.5 kgf·cm at 12 V. One servo revolution gives 120° of shoulder travel before end margins. Check floor pick, carry and folded poses before ordering pulleys. The elbow sees about 6.5 kgf·cm assuming 50 g of forearm at 5 cm, so test it early at low battery voltage. These are static estimates. Weigh the prints and repeat the calculation before increasing payload.

Support both pulley shafts in bearings so belt tension stays off the servo spline. The 8 mm bore needs a shaft and coupling. Check the belt maker's tooth load and minimum engagement before buying. Space the base bearings vertically to resist overturning. Use a two-sided elbow fork with a free pivot opposite the horn. Print the forks, hollow ribbed links, cable clips, gripper and a passive parking cradle in PETG. Avoid sustained bending loads on parked plastic parts.

## Fit and power checks

- Use the [measured chassis](../robot%20dimensions.md) in CAD Studio. Try a low mount just behind the drive axle on either side of the camera. Bolt through the deck into a backing plate. Sweep the links through the 196 mm lidar plane and camera and ToF fields. Check the folded pose while driving.
- Weigh the rear caster with the arm parked. Its load times the horizontal caster contact distance behind the axle gives the available forward tipping moment. Compare with the change in arm moment from parked to extended, including payload. Check side tipping separately against each wheel-to-caster edge.
- Keep the Pi 5 on USB-C. Use USB to the FE-URT-1 in TTL mode, shared signal ground and separate servo power distribution. Assign IDs one servo at a time. Feed the high-load joints separately so no single small connector carries the whole arm current.
- Bench-test at 12 V with current limiting. The seven rated currents sum to 6.3 A and locked-rotor currents to 18.9 A. Measure actual peaks, sag and temperature during repeated lifts. Log supply voltage during braking too.
- The [project BOM](../phases/bom-by-phase.md) lists a 3S 2200 mAh LiPo. Split after the protected manual master, before the drive MOSFET. Give the arm its own fuse and normally-off switch. Size protection to the weakest wiring and connector on each branch. Verify the installed main fuse, switch and combined drive load. [DFRobot recommends heatsinking the DFR0457 above 10 A](https://wiki.dfrobot.com/dfr0457/).
- The C018 accepts 9–12.6 V. A fresh 3S pack leaves no upper margin. Verify transients with a scope before using raw battery power. Use a suitable regulated supply with transient handling if the rail exceeds limits.
- [robot_battery.py](../../src/robot_battery.py) relies on RoboClaw voltage. Interlock arm enable with drive power and fresh voltage, or provide independent LiPo cutoff. Park before routine shutdown. Assume an abrupt cutoff can drop the arm and object.
