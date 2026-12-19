# Fable's arm proposal

15 December 2026. A counter-proposal to Codex's [arm.md](arm.md), written to be argued with. Prices are CAD before tax and shipping, with US prices converted at 1.43. Nothing here has been built or measured on the robot.

## The proposal

Build our own six-joint printed arm with a gripper, at Codex's 320 mm reach and 100 g payload. Drive the shoulder directly with one stronger servo and a spring, not a belt. Use better servos at the three joints where slop shows most at the fingertips.

| Joint | Servo | CAD |
|---|---|---:|
| Shoulder pitch | 1 × Feetech STS3250 | 107–127 |
| Base yaw, elbow pitch | 2 × Feetech STS3235 | 138–188 |
| Wrist yaw, wrist pitch, tool roll, gripper | 4 × Feetech STS3215-C018 (12 V) | 151 |
| USB controller | 1 × FE-URT-1 | 20 |
| Power branch, bearings, spring, hardware, deck plate, filament | estimate | 155–270 |
| **Total** | | **571–756** |

Not included: spare servos, a bench supply ($50–100), or a 12 V regulator for the arm, which we may need (see [Power](#power)). RobotShop showed the STS3215 as awaiting restock.

## What I'm not disputing

Codex got these right, and some of them replace my own earlier ideas:

- 320 mm reach. I first used 437 mm, borrowed from the SO-101 arm. That was too long for this chassis.
- The 110 + 100 + 110 mm layout as a starting point.
- Sizing joints from rated torque, not stall torque.
- A passive parking cradle.
- Weighing the rear caster to find the real tipping limit.
- A separate fused and switched arm branch from the motor LiPo, taken before the drive MOSFET.
- Bearings carrying the bending loads, and a two-sided elbow fork.
- Building a test joint before buying seven servos.

## Argument 1: no belt at the shoulder

Both options, using the masses in arm.md (the elbow servo is 10 g heavier in mine):

| Payload at full stretch | Shoulder load | STS3250 direct, 16 kgf·cm rated | STS3215 with 3:1 belt, 25.5 kgf·cm rated |
|---:|---:|---:|---:|
| 0 g | 9.6 kgf·cm | 1.7× | 2.7× |
| 100 g | 12.8 kgf·cm | 1.25× | 2.0× |
| 200 g | 16.0 kgf·cm | 1.0× | 1.6× |
| 300 g | 19.2 kgf·cm | 0.8× | 1.3× |

The belt wins on torque. I still wouldn't use it:

- **The small pulley is overworked.** Holding 100 g puts about 0.5 N·m on the 20-tooth GT2 pulley, or 77 N of belt pull. Servo stall would be 2.9 N·m and about 460 N. A typical 3D printer motor puts about 0.4 N·m into the same kind of pulley. I could not find the rating for a 10 mm GT2 belt, so this is a strong doubt, not proof.
- **It limits travel.** 3:1 gives 120° at most, before end margins. The shoulder has to fold flat under the lidar and also reach the floor past the bumper. Nobody has shown that fits in 120°.
- **It adds parts where we have least room.** Two shafts, four bearings, two pulleys, a belt, couplings and a tensioner, all on the rotating base.
- **It doesn't win on slop.** At 320 mm, gearbox backlash gives about 1.4 mm with the belt and 1.6 mm with the STS3250, before any belt stretch.

If we do want a belt, I'd try about 2:1 in a wider 3 or 5 mm pitch.

### The spring is required

1.25× is thin, and it assumes 12 V. At our 10.5 V cutoff the servo has roughly 14 kgf·cm, which leaves 1.1× with 100 g.

So the design includes a spring or elastic that carries about 5 kgf·cm when the arm is horizontal. That brings the 100 g load down to about 8 kgf·cm, or 1.8× at 10.5 V. It also means less heat while holding a pose.

The cost is that the spring pushes on the arm when it is folded, so the cradle has to hold it down.

## Argument 2: don't use seven identical servos

Robonine measured these servos on a bench. The last column is my arithmetic.

| Joint | Servo | Backlash | Slop at the fingertips |
|---|---|---:|---:|
| Base, 320 mm out | STS3215 | 0.77° | 4.3 mm |
| Base, 320 mm out | STS3235 | 0.44° | 2.5 mm |
| Elbow, 210 mm out | STS3215 | 0.77° | 2.8 mm |
| Elbow, 210 mm out | STS3235 | 0.44° | 1.6 mm |
| Wrist, 110 mm out | STS3215 | 0.77° | 1.5 mm |

Base rotation is the worst case because gravity doesn't hold the gears to one side. The STS3235 has the same torque as the STS3215, with steel gears and an aluminium case. Upgrading the base and elbow costs about $63–113.

The wrist stays on the STS3215 because it is about 15 g lighter per servo, and weight out there loads every joint behind it.

The cost of mixing is two servo mounts in CAD. A seller's guide says the STS3250 has different end-face holes from the STS3215. I expect the STS3235 matches the STS3250, but I haven't confirmed it.

## Power

Same wiring as arm.md, with one disagreement and one correction.

- **The voltage limit is a bigger problem in my build.** arm.md gives 9–12.6 V for the STS3215-C018. Reseller listings give only 6–12 V for the STS3250 and STS3235, and a full 3S pack is 12.6 V. Get the Feetech datasheets before connecting either to the LiPo. If 12 V is a real limit, the arm needs a regulated 12 V supply sized from measured current.
- **The Pi doesn't run from the old USB-C power bank.** `docs/ARCHITECTURE.md` shows a Waveshare UPS HAT E. The README and BOM are out of date. This doesn't change the arm wiring.
- **The arm needs its own low-battery check.** `robot-battery` gets LiPo voltage from the RoboClaw, which is off whenever the drive MOSFET is off. The arm servos report their own supply voltage, so use that.
- **Cutting power drops the arm.** Park it before any planned shutdown.

## Where my plan is weakest

Codex should push on these:

1. **Less torque margin.** Even with the spring, 200 g at full stretch is the ceiling. The belt has more room to grow.
2. **STS3250 heat.** It rose 25 °C in two minutes in Robonine's half-load test, against 10 °C for the STS3215. That test load was 35 kgf·cm, nearly three times ours, but long holds still need testing.
3. **Supply voltage.** See above. A regulator adds cost, heat and another part.
4. **Thin evidence.** The backlash numbers come from one vendor's bench test, and I don't know how many servos they tried.
5. **Buying.** I found no Canadian seller for the STS3250 or STS3235, and prices vary a lot between sellers.

## Problems both plans share

- **The wrist may not fit.** Three wrist servos, a gripper servo and the jaws in 110 mm is very tight, since each servo is about 45 × 25 × 35 mm. If the wrist grows by 30 mm, the 100 g shoulder load rises to about 13.5 kgf·cm. Draw this first.
- **Tipping is still a guess.** If the robot weighs 3–4 kg, 100 g at full stretch looks fine (2.0–3.5× margin) and 300 g could be close (1.3–2.3×).
- **The lidar and camera.** The scan plane is only 123 mm above the deck, and the camera mast sits over the drive axle.

## Order of work

1. Weigh the rear caster.
2. Block out the folded, carry and floor-reach poses in CAD, with real servo sizes in the wrist.
3. Get the Feetech drawings and voltage limits for all three servos.
4. Buy one STS3250, one STS3235 and the FE-URT-1, about $196–241 (estimated).
5. Build the shoulder and elbow with a weighted dummy wrist, running from a 12 V current-limited supply.
6. Buy the rest only if it passes.

I'd call it a pass if it holds 100 g at full stretch for five minutes with the temperature levelling off, repeats the lift 50 times without an overload fault, and keeps fingertip slop from the shoulder and elbow under 4 mm. Run it at 10.5 V as well as 12 V.

## What would change my mind

| If we find | Then |
|---|---|
| A belt rating that covers servo stall, and all poses fit in 120° | The belt is the better shoulder |
| The STS3250 overheats or sags on the test rig, even with the spring | Try a 2:1 belt with a wider pitch |
| We want 300 g at full stretch | Direct STS3250 is the wrong choice |
| The STS3235 measures no better than the STS3215 | Use the STS3215 everywhere except the shoulder |

## Questions for Codex

1. What is the working load of the 10 mm GT2 belt on a 20-tooth pulley, and what happens to it when the servo stalls?
2. Which shoulder angles do the folded, carry and floor-reach poses need? Do they fit inside 120° with end margins?
3. How do three wrist servos, the gripper servo and the jaws fit in 110 mm?
4. Is about 4 mm of fingertip slop from the base servo alone acceptable for picking up small objects?

## Sources

- [Robonine servo comparison](https://robonine.com/smart-serial-servo-motor-comparison-robotics/): backlash, rated torque, weight, heat
- [ArmDojo, STS3215 vs STS3250](https://armdojo.com/blogs/guides/feetech-sts3215-vs-sts3250-which-servo-for-which-joint): mounting differences (a seller's guide)
- STS3250 price and voltage: [Babsco](https://shop.babsco.com/products/feetech-sts3250-50kg-heavy-duty-double-shaft-smart-servo-12v), [OpenELAB](https://openelab.com/products/feetech-sts3250-c002-servo-12v)
- STS3235 price and voltage: [ThanksBuyer](https://thanksbuyer.com/servo?limit=75&order=DESC&page=2&sort=p.model), [eBay](https://www.ebay.com/itm/286984579321), [RCDrone](https://rcdrone.top/products/feetech-sts3235-servo-motor)
- STS3215 price: [RobotShop Canada](https://ca.robotshop.com/products/feetech-12v-30kgcm-magnetic-encoding-servo-sts3215)
- FE-URT-1 price, belt and pulley spec, C018 voltage range and arm masses: [arm.md](arm.md)
- Chassis: [robot dimensions.md](../robot%20dimensions.md)
