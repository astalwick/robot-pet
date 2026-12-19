> **Archived CAD Studio concept.** Use [the current build guide and shopping list](head.md) for all purchases and prints.

# CAD Studio brief · Bloop’s head and neck

Create a **new, standalone parametric assembly** of an expressive robot head on a fixed-length neck. Start with a small clampable bench base. The underside of that base is the only mounting reference. Leave the existing robot model untouched. Exclude the chassis, cover, lidar, body camera and dock.

The first question is whether three full-size ST3215 servos can give the head a natural range of motion while keeping it compact. Build the moving mechanism and its component envelopes first. Finish the enclosure once the motion works.

## Appearance

Give the head a soft rectangular outline with generous corner radii, a warm ivory printed shell, a recessed charcoal faceplate and two round animated eyes. Use a slim black U-shaped cradle and small amber pivot caps. A real camera lens sits between the eyes. Leave the displays visually dominant. Keep fasteners off the front and make the rear cover removable.

Show the personality through posture. In the hero view the head should glance to one side, look slightly up and cock to one side. Also show a neutral front view so we can judge eye spacing.

## Starting parameters

Use millimetres and degrees. Take the origin at the centre of the pan axis on the underside of the base. +X is forward through the face, +Y is the head’s left, +Z is up. The three joint controls should move the actual parts. Zero puts the face forward, upright and level.

| Parameter | Start with | Design intent |
|---|---:|---|
| Shell width × height × depth | 140 × 85 × 75 | Excludes cradle and pivot caps. Report the complete outside dimensions too. |
| Eye spacing, centre to centre | 70 | Symmetric about the face centreline. Adjust for the camera and its connector. |
| Eye centre height above base underside | 250 | Standalone proportion, adjustable by changing tube length. No lift mechanism. |
| Neck tube | 20 OD × 1.5 wall | Round hollow aluminum. Start with a 17 bore and check cable passage. |
| Pan | −120° to +120° | About vertical. First prototype should reach at least ±90°. |
| Pitch | 40° down to 65° up | About the cradle’s left–right axis. Positive control looks up, a negative right-hand rotation about +Y. |
| Roll | −25° to +25° | About the direction the camera is looking, after pitch. |
| Shell wall | 2.4 | PETG starting point. Thicken locally at mounts. |

Use the [Waveshare ST3215 12 V, SKU 22414](https://docs.waveshare.com/ST3215_Servo) for **all three axes**. Use its dimensioned drawing or STEP model for output-axis offset, mounting tabs, horn, idler side and connector locations. For rough layout allow about 45.2 × 24.7 × 35 mm and 55 g each. Include the horn fastener, cable exit, plug removal path and screwdriver access. If accurate geometry is unavailable, mark the affected features provisional and leave final drilling dimensions open.

## Build from the base upward

1. **Pan base.** Put the stationary pan servo inside a printed bench pedestal. Start with its shaft pointing up. Have a bearing-supported hub carry the neck and head. Drive the hub from the horn and clamp the tube into the hub. Give the pedestal two flat clamp tabs, a removable access panel and a rear cable exit. Size the pedestal around the mechanism. No robot-specific bolt pattern.
2. **Neck.** The tube rotates with the hub. Reserve a side cable entry above the pan horn so the harness can enter the bore without passing through the solid servo shaft. Leave a protected slack loop in the pedestal for both pan limits. Provide a removable clamp at the top.
3. **Pitch.** Put a U-shaped cradle on the tube. Mount the pitch servo in one cheek, with a coaxial bearing or idler on the other. The cheeks carry an inner tilting frame. Start the pivot at the shell’s mid-height and mid-depth, then bring it close to the moving assembly’s centre of mass. Leave the front and back free to swing. Keep the neck outside the shell.
4. **Roll.** Mount the roll servo on the tilting frame, its output pointing forward. Use a supported central hub to rotate the face, camera and shell together inside the cradle. The roll axis follows pitch. Keep the side pivots attached to the tilting frame so they cannot lock the rolling shell. If the shell hits the side pivots, first try a stationary rear housing on the pitch frame with a rolling front pod. Show the resulting seam and clearance.
5. **Service access.** Make the face a removable module. The rear cover should come off without disturbing the pitch bearings. Keep the displays and camera attached to the same moving part. Show how to change one display and reach each horn screw.

## Package the actual electronics

| Part | Qty | Space to reserve |
|---|---:|---|
| [Waveshare 19192 round LCD](https://www.pishop.ca/product/240x240-general-1-28inch-round-lcd-display-module-65k-rgb/) | 2 | 40.4 × 37.5 mm PCB each, 32.4 mm visible circle. Include the header and leads. |
| [OV2710 UCB-2M271S USB camera](https://hupuu.com/camera/1-2.7-ov2710-usb-camera-board-mjpeg-yuy2-38mm-32mm-uvc-usb-camera-module) | 1 | Use a provisional 38 × 38 mm board plus adjustable lens barrel and plug. Verify the exact board before printing. |
| [Seeed XIAO ESP32-S3](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) | 1 | 21 × 17.8 mm board plus USB-C plug and wire bends. |
| [NanoHub USB 2.0, two-port](https://muxtronics.nl/nanohub.html) | 1 | 11.6 × 12.4 mm bare board plus soldered leads and strain relief. |
| [DFRobot DRI0057 servo adapter](https://www.dfrobot.com/product-3002.html) | 1 | 42 × 33 mm board plus terminals, headers, jumpers and servo plugs. Mount on the head end of the neck, preferably on the cradle to reduce moving mass. |

**Check the face stack in section.** At 70 mm eye spacing the clear gap between two 40.4 mm boards is only 29.6 mm. Set the camera PCB behind the display boards with just the lens projecting through the gap. Check the lens against the roll hub, stray light from the LCDs and clipping by the bezel. Shift the lens upward or deepen the shell if necessary. Leave a replaceable camera carrier. Omit stereo hardware from this version.

Route one flexible USB 2 lead and one servo power/ground/data harness up the neck. Show service loops at all three axes, strain relief and clearance from pivots. Check the largest connector against the bore and identify any lead that must be terminated after threading. No camera ribbon crosses a joint. Model the actual harness in the final clearance pass.

## Prove the motion

- Check the neutral pose and sweep each joint. Test pitch and roll together at all four extreme combinations, then repeat at both pan limits. Check intermediate angles as well as endpoints. Include plugs, screw heads, the cradle, base and wires in the inspection.
- The neutral shell’s half-diagonal in side view is about 57 mm. Roll changes the swept volume. Check the actual lower corners against the crossbar and tube and the upper corners against the cheeks. Aim for at least 2 mm between unrelated moving printed surfaces, with extra room for wiring.
- Report the first interference and angle if a target fails. Try moving the crossbar, widening the cradle or shifting the pivot before reducing travel. Keep 50° upward pitch as a documented fallback. Keep the full-size servos in the first layout so we can see what they cost in size.
- Estimate the mass carried by each axis and the offset from its pivot. Identify assumed masses. Show where the head settles if torque is released. Flag uncertain balance or cable behaviour for a physical test.

## Deliverables

Save the editable assembly as a separate project. Use named parts and adjustable joint angles. Provide a neutral front view, a side section through the camera and roll drive, an exploded view, and a three-quarter view at 30° pan, 20° up and 15° roll. Include a short table of actual travel, minimum clearances, assembled dimensions and unresolved measurements. Distinguish simulated travel from visual estimates.

Once the layout clears, export the assembly as STEP and each printable part as a separate STL or 3MF in millimetres for a Bambu X2D. Start with PETG and print small bearing, tube-clamp and servo-fit samples before the full enclosure. List the purchased bearings, shafts, horns, fasteners and inserts with sizes and quantities derived from the design.
