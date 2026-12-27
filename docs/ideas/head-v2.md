# Head v2 notes

What we learned building v1, for whenever we make a v2.

## Pan base

- The base housing worked well.
- The two M2 × 5 screws that hold the servo's ears sit in a deep pocket and were tricky to reach with the tools at hand. Make them easier to get a screwdriver onto.

## Neck foot

- The four M2 × 10 screws cut their own threads in the plastic, down inside the tube socket. It was very hard to tell "snug" from "past snug and stripping". Give them metal threads (heat-set inserts or nuts) so they tighten to a definite stop.
- Getting 14 wires round the corner from the tube to the rear opening was the worst part of the wiring: a blind 90 degree turn in a cramped space, ending at a hard plastic edge. Make it a wide, smooth curve with a rounded exit, or let the foot open up so the wires can be laid in.

## Displays

- Plug each display's cable in before screwing the display to the carrier, and thread the wires through as it goes on. With the display already mounted there is no room to push the connector in properly. In v2, either open up the carrier around the connector or make this the written order.

## Pitch servo

- Be super clear about which way the horn goes. The v1 guide and README said "arms up and down", which is wrong. The arms go front to back, across the servo's case, to match the slot in the pitch drive. The pan and roll horns go along the case. Show a picture of each, or make all three the same.
- The horn can't be set exactly level: the servo's teeth only offer positions slightly to either side. Take the nearest and correct the rest in software.
- Put a small plug on its three wires inside the head. In v1 they are soldered, so taking the head off the neck, or replacing the rear shell, means cutting them and soldering them again. The XIAO and camera already unplug.

## Camera

- Say in the guide that the white plastic cover on the camera's back stays on, and that its four corner screws come out and are replaced by the longer M2×10s, which go through the board and cover into the tray.

## Rear shell

- Cut a slot from the left wire hole to the shell's open front edge, so the shell slips on and off over the wires. In v1 the wires are threaded through a closed hole, so the shell can't be replaced without undoing them.
