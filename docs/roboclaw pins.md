RoboClaw 2x7A, signal pins. Checked by hand on 2026-12-26, except where noted.

Hold the board so the row of pins at the board edge is on top, with the three
empty columns on the left. The top row is only 5 pins long.

column   1      2      3      4       5      6      7      8      9      10
top      empty  empty  empty  ORANGE  RED    -      -      -      -      -
middle   empty  empty  empty  empty   empty  WHITE  BLUE   RED    RED    empty
bottom   empty  empty  empty  BROWN   empty  BLUE   WHITE  BLACK  BLACK  empty
label    S5     S4     S3     S2      S1     EN2    EN1    + -    + -    LB IN

ORANGE = PI pin 10
RED in column 5 = PI pin 8
BROWN = PI pin 6 (ground)
Column 6 = LEFT motor encoder signal
Column 7 = RIGHT motor encoder signal
Column 8 = LEFT motor encoder power
Column 9 = RIGHT motor encoder power

Columns 6 and 7 have white and blue the opposite way round. Keep it that way.
Column 10 was read as empty from photos.

Left and right are the robot's own, traced by hand from behind it. The code says
M1 = left, and the datasheet pairs M1 with EN1, which here goes to the right
motor. Not explained yet. Put the wires back as listed, don't "fix" them.
