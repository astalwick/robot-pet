# Bloop’s expressive head and neck

17 December 2026 · Text2CAD design · Unbuilt prototype · Canadian dollars

**Full order · Longueuil, Québec · about $475 with tax, plus ARobot and RotorQuest freight.** This estimate assumes Montréal pickup at ABRA, existing PETG and $5 for remaining supplies. Buy all three servos together. Check the servo package and regulator fit below before paying.

[All six carts in one CSV](head-order.csv) · [DigiKey import](head-digikey.csv) · [Parts and product links](#full-bill-of-materials)

## Prototype status

**Current shopping list.** Use this guide for the full BoM and [head-digikey.csv](head-digikey.csv) for the five DigiKey lines. Bench-test one of the three servos and print the fit samples first. Hold the full print.

| Before | What still needs to pass |
|---|---|
| Connecting the Pi to the chassis servo adapter | Confirm the adapter’s UART output is safe for 3.3 V logic. Test servo communication and both displays together. |
| Closing the head | Fit the B0446 and remove the NanoHub placeholder in CAD, then check the real plugs, mount, solder joints and moving harness. |
| Relying on USB power | Test the head branch and the Pi’s total load separately using the [power checks below](#power-data-and-cables). |
| Cutting the tube and fitting the base | Check the 29 mm motor gap, printed fits, lidar height and scan clearance. |
| Using the head while parked | Add a head power request to the battery controller and test shutdown, loss of commands and drive inhibition. |

## Shop by supplier

| Order | Parts CAD | Delivery to Longueuil |
|---|---:|---|
| [ARobot](#arobot) | $84.00 | Rate at checkout. Verify three complete sets first. |
| [RobotShop Canada](#robotshop) | $128.52 | [Free standard over $100](https://ca.robotshop.com/policies/shipping-policy). Keep the on-demand camera with both displays. |
| [Harfington](#harfington) | $34.12 | [Free standard over $30 CAD](https://www.harfington.com/pages/shipping-delivery), estimated 6–14 days. Select Canada/CAD. This is an import. |
| [DigiKey Canada](#digikey) | $49.59 | [$15 standard, duties included](https://www.digikey.ca/en/help-support/delivery-information). Combine with another $50.41 of eligible items only if already planned. |
| [ABRA Montréal](#abra) | ~$76.89 | [Store pickup](https://abra-electronics.com/montreal-store.html?currency=USD&sl=en) at 5465 Côte-de-Liesse, Montréal. [Delivery](https://abra-electronics.com/ordering-and-shipping-info.html) is quoted separately. |
| [RotorQuest](#rotorquest) | $19.99 | Shipping to Longueuil calculated at checkout. |
| **Merchandise** | **$393.11** | **$408.11 with known freight** |

**Delivered estimate.** Add the ARobot and RotorQuest shipping quotes and, if applicable, ABRA shipping to $408.11. Allow $5 for remaining small supplies. Applying [Québec GST and QST](https://www.canada.ca/en/revenue-agency/services/tax/businesses/charge-collect-which-rate/calculator.html) at 14.975% to the resulting $413.11 gives **$474.97 plus tax-inclusive unquoted freight**. Assuming $15 each for ARobot and RotorQuest shipping before tax and ABRA pickup, budget **$509.47**. Actual tax collection, import fees and travel costs can vary. No checkout was completed.

**Two decisions before checkout**

1. [ARobot](https://arobot.ca/products/sts3032-smart-servo) showed the 6 V STS3032 in stock, but its listing omits the variant suffix, hardware and available quantity. Ask [contact@arobot.ca](https://arobot.ca/policies/privacy-policy) whether all three are **C001 single-shaft, with Ø18 mm round metal horn and M2.3 × 5 centre screw each**. The [BABSCO listing](https://shop.babsco.com/products/feetech-sts3032-c001-4-5kg-single-shaft-compact-smart-servo-6v) explicitly lists C001 and a metal disc horn, US$110.97 for three plus international freight by quote. Use it only if ARobot cannot supply the required sets.
2. Mount the [Hobbywing UBEC 5A AIR 30607000](https://www.hobbywingdirect.com/collections/accessories/products/ubec-5a-air) in the chassis. Allow 50 × 17 × 10 mm plus space for the leads. Select 6 V and verify the output before connecting the servo adapter. RotorQuest listed it in stock at $19.99 CAD.

**When five suppliers make sense.** If [RobotShop’s standard XIAO](https://ca.robotshop.com/products/seeed-studio-xiao-esp32s3-2x-7-pin-header-unsoldered-w-antenna) returns to stock, compare it with [ABRA’s PI5-SC1636](https://abra-electronics.com/robotics-embedded-electronics/raspberry-pi-en-3/hubs/pi5-sc1636-raspberry-pi-usb-3-hub.html) at about $24.95. Skip DigiKey only if the XIAO, hub, USB leads, fuses and harness headers together cost less than $64.59 and are available elsewhere. The RobotShop product page showed restocking when checked.

## Full bill of materials

Prices are planning figures in CAD for complete packs. Use the **order quantity** column. For ABRA category links search the exact code in CAD. The CSV includes the same lines and excludes shipping, taxes and the separate supplies allowance.

### ARobot

| Code | Qty to order | Item | Unit CAD | Line CAD |
|---|---:|---|---:|---:|
| [STS3032](https://arobot.ca/products/sts3032-smart-servo) | 3 | Single-shaft C001 with round horn and centre screw, confirm before paying | $28.00 | $84.00 |
| **Subtotal** | | | | **$84.00** |

### RobotShop

| Code | Qty to order | Item | Unit CAD | Line CAD |
|---|---:|---|---:|---:|
| [RB-Adu-333](https://ca.robotshop.com/products/arducam-8mp-imx179-usb-camera-module-w-wide-angle-115-m12-lens-windows-linux-android-mac-os) | 1 | Arducam B0446 Standard Module, on demand | $85.70 | $85.70 |
| [RB-Wav-593](https://ca.robotshop.com/products/waveshare-240x240-general-128inch-round-lcd-display-module-65k-rgb) | 2 | Waveshare 1.28-inch 240 × 240 SPI round LCD, non-touch | $21.41 | $42.82 |
| **Subtotal** | | | | **$128.52** |

### Harfington

| Code | Qty to order | Item | Unit CAD | Line CAD |
|---|---:|---|---:|---:|
| [6705-2RS](https://www.harfington.com/en-ca/products/p-1872779) | 2 | Two bearings per pack, 25 × 32 × 4 mm. Use all four | $11.60 | $23.20 |
| [6701-2RS](https://www.harfington.com/en-ca/products/p-1872705) | 1 | Five bearings per pack, 12 × 18 × 4 mm. Use one | $10.92 | $10.92 |
| **Subtotal** | | | | **$34.12** |

### DigiKey

| Code | Qty to order | Item | Unit CAD | Line CAD |
|---|---:|---|---:|---:|
| [1597-113991114-ND](https://www.digikey.ca/en/products/detail/seeed-technology-co-ltd/113991114/19285530) | 1 | Seeed XIAO ESP32S3, standard | $11.70 | $11.70 |
| [2648-SC1636-ND](https://www.digikey.ca/en/products/detail/raspberry-pi/SC1636/24627134) | 1 | Official Raspberry Pi USB 3 Hub for chassis | $17.59 | $17.59 |
| [F989-ND](https://www.digikey.ca/en/products/detail/littelfuse-inc/0297005-WXNV/146583) | 2 | Littelfuse 0297005.WXNV MINI 5 A, one spare, provisional | $0.58 | $1.16 |
| [900-0022035035-ND](https://www.digikey.ca/en/products/detail/molex/0022035035/403302) | 4 | Molex 5267 3-pin PCB header, trial harness parts | $0.32 | $1.28 |
| [Q1238-ND](https://www.digikey.ca/en/products/detail/qualtek/3021090-01M/9738738) | 2 | Qualtek 3021090-01M, USB 2.0 A to C, 1 m, XIAO trial and servo bench setup | $8.93 | $17.86 |
| **Subtotal** | | | | **$49.59** |

### ABRA

| Code | Qty to order | Item | Unit CAD | Line CAD |
|---|---:|---|---:|---:|
| [WAVE-25514](https://abra-electronics.com/electromechanical/motors/motor-controllers/wave-25514-serial-bus-servo-driver-board.html) | 1 | Waveshare Bus Servo Adapter (A) | $9.95 | $9.95 |
| [4100-1012-0150](https://abra-electronics.com/servocity.html?currency=CAD&items_per_page=128&layout=products_without_options&page=6&sort_by=price&sort_order=asc) | 1 | goBILDA aluminium tube 12 OD × 10 ID × 150 mm | $6.65 | $6.65 |
| [SC-H-M2x4MM](https://abra-electronics.com/3d-printers-en/screws-and-bolts/?currency=CAD&items_per_page=128&layout=products_without_options&sl=en&sort_by=timestamp&sort_order=asc) | 1 | M2 × 4, pack of 10 | $1.31 | $1.31 |
| [SC-H-M2x5MM](https://abra-electronics.com/3d-printers-en/screws-and-bolts/?currency=CAD&items_per_page=128&layout=products_without_options&sl=en&sort_by=timestamp&sort_order=asc) | 2 | M2 × 5, pack of 25. Need 28 | $3.45 | $6.90 |
| [SC-H-M2x8MM](https://abra-electronics.com/3d-printers-en/screws-and-bolts/?currency=CAD&items_per_page=128&layout=products_without_options&sl=en&sort_by=timestamp&sort_order=asc) | 3 | M2 × 8, pack of 10. Need 20, ten spare | $1.47 | $4.41 |
| [SC-H-M2x10MM](https://abra-electronics.com/3d-printers-en/screws-and-bolts/?currency=CAD&items_per_page=128&layout=products_without_options&sl=en&sort_by=timestamp&sort_order=asc) | 1 | M2 × 10, pack of 25 | $3.68 | $3.68 |
| [SC-H-M3x8MM](https://abra-electronics.com/hardware/hexagonal-screws/m3-screws-nuts-and-washers/sc-h-m3x8mm-carbon-steel-m3-screw-with-hex-socket-8mm-10-pack.html) | 1 | M3 × 8, pack of 10 | $1.89 | $1.89 |
| [2800-0004-0012](https://abra-electronics.com/hardware/hexagonal-screws/m4-screws-nuts-and-washers/2800-0004-0012-m4-x-12mm-length-zinc-plated-steel-socket-head-screws-25-pack.html) | 1 | M4 × 12, pack of 25 | $6.38 | $6.38 |
| [2800-0004-0016](https://abra-electronics.com/hardware/hexagonal-screws/m4-screws-nuts-and-washers/2800-0004-0016-m4-x-16mm-length-zinc-plated-steel-socket-head-screws-25-pack.html) | 1 | M4 × 16, pack of 25 | $6.75 | $6.75 |
| [SC-H-M3-N](https://abra-electronics.com/hardware/metric-hardware-nickel-plated-nuts/) | 1 | M3 plain nuts, 20-pack, allowance | $1.75 | $1.75 |
| [SC-H-M4-N](https://abra-electronics.com/hardware/metric-hardware-nickel-plated-nuts/) | 1 | M4 plain nuts, 20-pack, confirm 3.2 mm height, allowance | $2.25 | $2.25 |
| [FHATAC-5A](https://abra-electronics.com/electromechanical/circuit-protection/fuseholders/) | 1 | Inline mini blade fuse holder | $2.75 | $2.75 |
| [W-S-22-1M](https://abra-electronics.com/wire-cable-accessories/wirecable/silicone-wire/w-s-22-1m-soft-and-flexible-22-awg-silicone-wire.html) | 1 | Flexible 22 AWG silicone wire, red and black, 1 m each | $8.45 | $8.45 |
| [WAVE-34171](https://abra-electronics.com/wire-cable-accessories/page-8/?currency=CAD&items_per_page=64&layout=products_without_options&sort_by=price&sort_order=asc) | 1 | Six 300 mm 5264-3P servo leads for harness fabrication | $5.95 | $5.95 |
| [3141-ADA](https://abra-electronics.com/wire-cable-accessories/wirecable/jumper-wire-assembly/3141-ada-premium-female-female-raw-custom-jumper-wires-40-x-6-150mm.html) | 1 | Female jumper leads for signals, 40 × 150 mm | $5.68 | $5.68 |
| [FIT221-3/32](https://abra-electronics.com/electromechanical/page-27/?currency=CAD&items_per_page=32&layout=products_without_options&sort_by=price&sort_order=asc) | 1 | Black 3/32 inch heat shrink tubing, 4 ft | $2.14 | $2.14 |
| **Subtotal** | | | | **$76.89** |

### RotorQuest

| Code | Qty to order | Item | Unit CAD | Line CAD |
|---|---:|---|---:|---:|
| [30607000](https://rotorquest.com/products/hobbywing-ubec-5a-air-2s-8s) | 1 | Hobbywing UBEC 5A AIR, 2S–8S, set to 6 V | $19.99 | $19.99 |
| **Subtotal** | | | | **$19.99** |

**Assembly supplies.** Reuse the centre Adafruit 3967 ToF, Pi, UPS, 3S pack, lidar, ReSpeaker, controller adapter, chassis, grey and charcoal PETG and existing cables. Allow $5 for minor consumables from existing stock. Check display leads, insulation, strain relief and camera screws. Check included leads before adding spares. A new spool, separate hub supply and independent cutoff are outside the estimate.

**USB leads.** The two Qualtek leads are shielded data cables for initial testing. Flex life, plug clearance and fit through the neck are unverified. For a softer jacket substitute the [SparkFun CAB-25630 flexible silicone cable](https://www.sparkfun.com/usb-a-to-usb-cable-1m-usb-2-0-flexible-silicone.html) if locally available. Retain the camera’s own lead. A USB power meter is optional and excluded. It measures draw and voltage at the test point, not the port rating.

**Harness.** The 5267 headers are candidates for a soldered breakout. The [Molex headers](https://www.molex.com/en-us/products/part-detail/0022035035) are rated for 3 A per contact. Split the 6 V supply before these headers so no one contact carries all three servo loads. Verify plug fit and polarity. The cable pack alone does not split the bus. Keep servo power off jumper wires. Confirm the proposed 5 A fuse suits the complete input branch and its smallest conductor and connector before energizing. See [power checks](#power-data-and-cables).

**Bearings.** The two bearing lines alone clear Harfington’s free standard threshold. The smaller [150 mm goBILDA tube at ABRA](https://abra-electronics.com/servocity.html?currency=CAD&items_per_page=128&layout=products_without_options&page=6&sort_by=price&sort_order=asc) covers either proposed cut. If the bearings are unavailable or import charges erase the savings, [Bearings Canada 6705](https://bearingscanada.com/products/mr6705-2rs-radial-ball-bearing-double-s) × 4 and [6701](https://bearingscanada.com/products/6701-2rs-bearing-12x18x4-sealed) × 1 were $68.66 before shipping. Test printed fits against the purchased stock.

### Fasteners

Quantities installed, excluding the three supplied horn centre screws. Three packs provide ten spare M2 × 8 screws. Use socket heads throughout.

| Size | Qty | Location |
|---|---:|---|
| M2 × 4 | 4 | Pitch horn |
| M2 × 5 | 28 | Servo ears 12, displays 8, caps and pivot 4, ToF 4 |
| M2 × 8 | 20 | Bearing retainers 8, roll cover 4, faceplate 4, tray 4 |
| M2 × 10 | 12 | Pan and roll horns 8, rear shell 4 |
| M3 × 8 and plain M3 nut | 4 pairs | Two radial screws per tube socket |
| M4 × 12 | 2 | Rear base holes |
| M4 × 16 | 2 | Front base holes through ToF bracket |
| M4 plain hex nut, 3.2 mm high | 4 | Two per printed nut bar. Nylocs are too tall |

That is 72 socket-head screws and eight nuts. Verify engagement and bottoming on the covers, shell, tray, LCDs, faceplate and ToF before tightening. Camera mounting hardware remains open until the actual module is fitted.

## What we’re building

Bloop should turn toward a speaker, look up, find a face and cock its head. The pupils can react before the servos move. The fixed body microphone supplies azimuth. Start at a listening pitch and let vision find the speaker’s height. A single colour camera supports tracking, curiosity and approximate spatial memory. Defer stereo depth and the arm. Preserve the budget for a dock.

- **Mechanism.** Pan at the front cross-channel rotates the upright tube. A centred rear roll housing rotates a horizontal U-shaped cradle around the back of the head. The pitch servo sits inside the head. The face, eyes, camera and shell move as one rigid unit. Pan and roll share a bearing-supported hub design. No moving face seam, belt, slip ring or continuous pan.
- **Appearance.** Rounded grey shell, recessed charcoal face, large cyan animated pupils and central lens. Matching side pivots. Keep the area below the chin open. Only the slender tube crosses the lidar beam.
- **Modelled size and travel.** 124.8 mm wide including pivots, 109.6 mm deep including rear support. Eye spacing 55 mm. Pan ±120°, roll ±25°, pitch 65° up and 40° down. Start physical tests with reduced travel. The checks sample poses and omit cable motion. The smallest reported running gaps are 1.0–1.55 mm.
- **Mount.** Four M4 fasteners on a 32 × 32 mm pattern attach directly to the front channel at the former camera mast. The parts list says 1121 low-side, the latest CAD assumes full-depth 1120 from photos. Confirm the web orientation and fit the sample with the motors installed. Reuse the forward ToF on its new bracket. Removing the mast also removes the fixed driving camera. Use a forward, level driving pose and recalibrate the moving view.
- **Manufacture.** PETG on the Bambu X2D. One square hacksaw cut and deburring for the tube. Printed ribs locate the bearings. Captive plain nuts clamp the tube. No tapping, tube drilling or heat-set inserts.

### Camera choice

Use the [Arducam B0446 drawing, PDF pages 4–5](https://www.uctronics.com/download/Amazon/B0446_Arducam_8MP_IMX179_USB_Camera_Module_Datasheet.pdf). The standard IMX179 module offers USB 2 UVC, 1080p30 MJPEG, a 115° horizontal view and a manually focused M12 lens. Test faces and nearby floor objects before locking focus. The USB IMX708 B0305 has a [listed 1.5 m near focus limit](https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/6552/B0305.pdf). The B044601 is a different variant.

**CAD change still required.** The Text2CAD source still models a provisional Hupuu camera. The B0446 board is 38 × 38 mm with 34 and 28 mm square mounting patterns, published overall depth 27.3 mm. Measure the actual lens, connector and cable departure. Model the complete lens holder and check for image clipping. Update the carrier, tray and faceplate as needed before printing them. The selected module has a microphone. Keep the ReSpeaker selected for directional audio.

### USB hub sourcing and fit

**Order the SC1636 for evaluation. Both layouts omit the head hub.** The Arducam still needs USB through the neck. Keep the XIAO beside the eyes and the servo adapter on the chassis. Remove the old NanoHub placeholder when revising the camera tray. The two printed mechanical hubs are still required.

- **A, preferred for testing.** Keep lidar and ReSpeaker on the Pi. Connect Xbox, camera and XIAO to the externally powered chassis hub. This leaves one Pi port and one hub port free. Allow for the [57.4 × 52.4 × 18 mm body and 80 mm captive lead](https://www.raspberrypi.com/documentation/accessories/usb.html), plugs and cable bends. Verify clearance under the cover. The [hub specifies 5 V at 3 A](https://www.raspberrypi.com/products/usb-3-hub/). The [UPS HAT E](https://docs.waveshare.com/UPS-HAT-E) has a 5 V Type-A output, but its individual current rating is unconfirmed. Verify supply and cable capability before relying on external power.
- **B, keep the hub as a spare.** Plug lidar, ReSpeaker, Xbox and camera directly into the Pi. Supply the XIAO and eyes from the UPS Type-A output and use a separate Pi UART for eye commands. Check GPIO 4/5 availability for UART2.

**Shell fit.** Retain 108 × 58 × 54 mm for the prototype. In a static STEP check, shifting only the rear section forward 2 mm left about 1.1 mm to the carrier. At 4 mm it touched. This approximation excludes the final camera and wiring. Shortening the back alone leaves the face overhang unchanged.

### Power, data and cables

- **Two batteries.** The Waveshare UPS HAT E powers the Pi and USB peripherals. The existing 3S motor pack feeds the drive system and a fused branch through the Hobbywing UBEC 5A AIR set to 6 V. Verify output with a meter before connecting servos. [FEETECH](https://www.feetechrc.com/Data/feetechrc/upload/file/20211019/6377025719620052024350972.pdf) lists 4–7.4 V input, 1.5 kgf·cm rated torque and 1.2 A stall at 6 V per servo. Three stalled total 3.6 A. Never feed raw 3S to these servos. [Waveshare’s adapter](https://docs.waveshare.com/Bus_Servo_Adapter_A) accepts 6 V and passes through the supply. Omit the earlier DRI0057 and Pololu regulator.
- **First prototype.** Use the existing switched motor rail after checking spare capacity and keeping the drive disabled during bench tests. [robot_battery.py](../../src/robot_battery.py) powers down at idle without a gamepad. The head will lose torque then. For idle interaction, implement a head power request with drive inhibition and working low-voltage protection, or budget a separately switched, independently protected branch. Test power loss and loss of commands.
- **Servo control.** Trial [Pi 5 UART4 on GPIO 12/13](https://github.com/raspberrypi/firmware/blob/master/boot/overlays/README) without flow control. Leave GPIO 14/15 to RoboClaw. Verify pin availability, 3.3 V compatibility and [adapter jumpers](https://docs.waveshare.com/Bus_Servo_Adapter_A/Product-Wiring-Example) before connection. The XIAO drives the two SPI displays.
- **USB leads.** The two Qualtek leads are shielded data cables for initial testing. Flex life, plug clearance and fit through the neck are unverified. For a softer jacket substitute the [SparkFun CAB-25630 flexible silicone cable](https://www.sparkfun.com/usb-a-to-usb-cable-1m-usb-2-0-flexible-silicone.html) if locally available. Retain the camera’s own lead. A USB power meter is optional and excluded. It measures draw and voltage at the test point, not the port rating.

**Harness.** Test two flexible USB leads in A, or camera USB plus eye power and UART in B, alongside the three servo conductors. Check the 9 mm passage, connector assembly and strain relief through full motion. The 6 × 2.4 mm open cradle groove needs a retention and clearance check, especially under the pivot cap. Keep loose loops above the scan.
- **USB budget.** Assuming lidar 700, ReSpeaker 300, Xbox 150, camera 300, XIAO 150 and eyes 65 mA, A puts about 1,000 mA plus hub upstream draw on the Pi and 665 mA of peripherals on the external branch. B puts 1,450 mA on the Pi and 215 mA on the UPS outlet. Both share one UPS. Confirm the [Pi current setting](https://docs.waveshare.com/UPS-HAT-E/FAQ) from `setup.sh` is active. Measure startup and simultaneous operation, checking for voltage drop, USB resets and backfeeding. The estimates exclude hub overhead and do not guarantee peak demand.

### Height and navigation

All heights below are millimetres above the silver frame top, 73 mm above the floor. **Keep the tube length adjustable until the lidar position is proven.** Start long. The first row is the current CAD. The others translate the upper assembly by the same amount as the beam and require a fresh clearance check.

| Scan plane | Tube cut | Eye centre | Neutral top |
|---:|---:|---:|---:|
| 97 | 95 | 160 | 189 |
| 105 | 103 | 168 | 197 |
| 110 | 108 | 173 | 202 |
| 123 (existing scan) | 121 | 186 | 215 |

At 97 the model reports 10.8 mm clearance above the beam and 28.7 below. The scanner body spans 51–106 mm. Pi wiring reaches 66 mm. Check the full scanner, motor, cover and cables. At 82 mm separation a 12 mm neck blocks about 8.4° straight ahead. Verify the actual shadow with a scan and keep the centre ToF clear.

Before driving, measure and update [sensor poses](../../src/robot_model.py) and [both navigation footprints](../../config/nav2.yaml). The current front extent is 60 mm ahead of the axle. The shell reaches about 87 mm straight ahead and about 106 mm in a sampled turned, pitched pose. Verify the full sweep including cables and account for obstacles above the scan. Use timestamped joint angles and the offset camera position when projecting observations into the map.

## Build order

1. Fit the channel outline and nut bars. Print the bearing, shaft, screw, servo and tube coupons in the final PETG settings. Match the fit parameters to the actual hardware.
2. Assemble one pan cartridge with the real horn and bearings. Check smoothness, backlash, tube grip, servo noise through the ReSpeaker and behaviour with power removed. This also tests the roll cartridge design.
3. Bench-test camera focus, USB current and both eyes. Confirm the harness can be threaded before soldering. Assign each servo a unique ID while connected individually before combining them.
4. Revise the camera mount and cable routing. Assemble the face and weigh it. Check pitch balance, moving cable loops and real travel. Test the full harness under simultaneous load before closing the shell.
5. Establish final scanner height, cut the tube, test the mount, then calibrate the robot and verify driving clearances.

**15 distinct prints, 18 installed pieces.** Print one each of pan base, sensor bracket, neck foot, roll housing, roll cover, yoke, horn cap, idle pivot, rear shell, faceplate, carrier and electronics tray. Print two each of hub, retainer and nut bar. Fit samples are extra.

## Local references

The Text2CAD project is local and Git-ignored. Its README covers the assembly sequence. Its CAD still uses the Hupuu camera and NanoHub placeholders. This guide supersedes both selections. The [December 15 proposal](head-2026-12-15.md) and [CAD Studio brief](head-cad-studio.md) are archived.

- Project folder `/Users/arlen/dev/robo-pet/artifacts/bloop-text2cad/`
- Assembly notes `README.md` and dimensions `src/dims.py` inside that folder
- First print `export/print/00_fit_samples.3mf`
- Camera drawing `references/Arducam-B0446.pdf`
