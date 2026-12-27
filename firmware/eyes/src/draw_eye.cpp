// Draws an eye like the ones in the renders of the head, but lit from within: a cyan disc with a bright
// core, soft corners, one glint, and a faint glow on the black around it.
// Sizes come from the head's CAD, where the screen shows a 32.4 mm wide circle.
#include "face.h"
#include <algorithm>
#include <math.h>
#include <string.h>

const float PI_F = 3.14159265f;

// In pixels.
const float PIXELS_PER_MM = EYE_SIZE / 32.4f;
const float DISC_RADIUS = 8.5f * PIXELS_PER_MM;
const float SCREEN_RADIUS = EYE_SIZE / 2 - 3;  // with a small margin
const float GAZE_REACH = 45;                   // how far the disc travels
const float CORNER_RADIUS = 15;                // where a lid cuts the disc
const float CORE_DEPTH = 34;                   // how far in from the edge it is brightest
const float GLOW_WIDTH = 38;
const float BEAM_THICKNESS = 5;  // half of it
const float ROLL_TAIL = 80;     // the band fades out above its front edge
const float WOBBLE_WIDTH = 9;   // how far a flicker pushes the picture sideways

// The glint and the lids are measured in disc radiuses from the middle of the disc.
const float GLINT_X = 3.2f / 8.5f;
const float GLINT_Y = -3.6f / 8.5f;
const float GLINT_RADIUS = 1.9f / 8.5f;
const float OPEN_LINE = 1.3f;       // where open lids wait, clear of the disc
const float SHUT_LINE = 0.3f;       // where the lids meet
const float SHUT_THICKNESS = 0.15f; // a shut eye is still a glowing line

// Distances change smoothly, so they are only worked out every few pixels and blended in between.
const int GRID = 4;
const int GRID_POINTS = EYE_SIZE / GRID + 1;

const float FLICKER_SECONDS = 0.5f;

ScreenLook SCREEN_LOOK = {0.55, 0.55, 6, 0.35, 0.6};

struct Color {
  float red, green, blue;
};

const Color EDGE = {0x18, 0xb4, 0xe4};
const Color CORE = {0x62, 0xf4, 0xf8};
const Color WHITE = {0xff, 0xff, 0xff};

static float clamp01(float value) {
  return value < 0 ? 0 : value > 1 ? 1 : value;
}

static Color mix(const Color& from, const Color& to, float amount) {
  return {from.red + (to.red - from.red) * amount,
          from.green + (to.green - from.green) * amount,
          from.blue + (to.blue - from.blue) * amount};
}

// The screens show few shades, so neighbouring pixels round differently to hide the steps in a gradient.
static uint16_t to_pixel(const Color& color, float light, int column, int row) {
  static const uint8_t DITHER[4][4] = {{0, 8, 2, 10}, {12, 4, 14, 6}, {3, 11, 1, 9}, {15, 7, 13, 5}};
  float rounding = DITHER[row % 4][column % 4] / 16.0f;
  int red = color.red * light * (31 / 255.0f) + rounding;
  int green = color.green * light * (63 / 255.0f) + rounding;
  int blue = color.blue * light * (31 / 255.0f) + rounding;
  return __builtin_bswap16(red << 11 | green << 5 | blue);
}

// How far a point is outside a heart as big as the disc: two round lobes on a square standing on its corner.
static float outside_heart(float x, float y) {
  const float SCALE = 0.68f;
  const float SOFTNESS = 0.07f;  // rounds off the tip
  x = fabsf(x) * SCALE;
  y = 0.55f - y * SCALE;  // from the bottom tip, pointing up
  float outside;
  if (x + y > 1) {
    outside = hypotf(x - 0.25f, y - 0.75f) - 0.35355f;
  } else {
    float along_side = std::max(x + y, 0.0f) / 2;
    outside = std::min(hypotf(x, y - 1), hypotf(x - along_side, y - along_side));
    if (x < y) outside = -outside;
  }
  return (outside - SOFTNESS) / SCALE;
}

// How far a point is outside a happy arc: a piece of a ring, with round ends.
static float outside_arc(float x, float y) {
  const float RADIUS = 0.82f;
  const float END_X = 0.74f, END_Y = -0.353f;  // where it stops, from the middle of the ring
  const float THICKNESS = 0.27f;               // half of it
  x = fabsf(x);
  y -= 0.58f;
  bool past_end = y * END_X > x * END_Y;
  return (past_end ? hypotf(x - END_X, y - END_Y) : fabsf(hypotf(x, y) - RADIUS)) - THICKNESS;
}

// How far a point is outside a scrunched eye: two thick lines that meet in a point next to the nose.
static float outside_scrunch(float outward, float y) {
  const float ACROSS = 1.10f, UP = 0.62f;
  const float THICKNESS = 0.24f;  // half of it
  outward += 0.6f;
  y = fabsf(y);
  float along = clamp01((outward * ACROSS + y * UP) / (ACROSS * ACROSS + UP * UP));
  return hypotf(outward - along * ACROSS, y - along * UP) - THICKNESS;
}

// How far a point is outside a spiral. It spins once for every 1 that turn goes up.
static float outside_spiral(float x, float y, float turn) {
  const float ARM_SPACING = 0.44f;
  const float THICKNESS = 0.11f;  // half of it
  float distance = hypotf(x, y);
  float arms = distance / ARM_SPACING - atan2f(y, x) / (2 * PI_F) + turn;
  float from_arm = fabsf(arms - floorf(arms) - 0.5f) * ARM_SPACING;
  return std::max(from_arm - THICKNESS, distance - 1);
}

struct Lids {
  float upper, lower;
};

// Where the edges of the lids are, some way across the disc.
static Lids lids_at(const EyePose& eye, float closed, float x, float outward) {
  float shut = SHUT_LINE - 0.15f * x * x;
  float upper = -OPEN_LINE + eye.upper_lid * (OPEN_LINE + SHUT_LINE) + eye.arch * x * x + eye.tilt * outward;
  float lower = OPEN_LINE - eye.lower_lid * (OPEN_LINE - SHUT_LINE) + eye.smile * x * x;
  upper += (shut - upper) * closed;
  lower += (shut - lower) * closed;

  float middle = (upper + lower) / 2;
  return {std::min(upper, middle - SHUT_THICKNESS / 2), std::max(lower, middle + SHUT_THICKNESS / 2)};
}

// How white a glint is at some distance from its middle.
static float glint_at(float x, float y, float radius) {
  float squared = x * x + y * y;
  if (radius <= 0 || squared >= radius * radius) return 0;
  return clamp01((radius - sqrtf(squared)) / 2);
}

struct Shape {
  float side, width, height;
  float heart, arc, scrunch, spiral;
  float turn;  // of the spiral
  float beam, beam_reach;
};

// What stays the same all the way down one column.
struct Column {
  float x;
  Lids lids;
  float upper_scale, lower_scale;
  float corner;
};

static Column column_at(const EyePose& eye, const Shape& shape, float closed, float x) {
  Lids lids = lids_at(eye, closed, x, shape.side * x);
  Lids next = lids_at(eye, closed, x + 0.01f, shape.side * (x + 0.01f));
  // A steep lid is closer than it looks straight up or down.
  float slope = 100 * shape.height / shape.width;
  return {x, lids,
          shape.height / hypotf(1, (next.upper - lids.upper) * slope),
          shape.height / hypotf(1, (next.lower - lids.lower) * slope),
          std::min(CORNER_RADIUS, (lids.lower - lids.upper) / 2 * shape.height)};
}

// How many pixels a point is outside the eye, below 0 on the inside.
static float outside_eye(const Shape& shape, const Column& column, float y) {
  float x = column.x;
  float past_lids = std::max((column.lids.upper - y) * column.upper_scale, (y - column.lids.lower) * column.lower_scale);
  if (past_lids > GLOW_WIDTH) return GLOW_WIDTH;
  float past_disc = hypotf(x, y) - 1;
  if (shape.heart > 0.01f) past_disc += (outside_heart(x, y) - past_disc) * shape.heart;
  if (shape.arc > 0.01f) past_disc += (outside_arc(x, y) - past_disc) * shape.arc;
  if (shape.scrunch > 0.01f) past_disc += (outside_scrunch(shape.side * x, y) - past_disc) * shape.scrunch;
  if (shape.spiral > 0.01f) past_disc += (outside_spiral(shape.side * x, y, shape.turn) - past_disc) * shape.spiral;
  past_disc *= shape.width;

  // Whichever is further out counts, rounded off where the two cross.
  past_lids += column.corner;
  past_disc += column.corner;
  float outside = std::max(past_lids, past_disc);
  if (past_lids > 0 && past_disc > 0) outside = hypotf(past_lids, past_disc);
  return std::min(outside - column.corner, GLOW_WIDTH);
}

// The same, while the shut lids turn into the line that an old TV draws across its middle, or back.
static float outside_light(const Shape& shape, const Column& column, float y) {
  float outside = outside_eye(shape, column, y);
  if (shape.beam == 0) return outside;
  float across = fabsf(column.x * shape.width);
  float down = (y - SHUT_LINE) * shape.height;
  float outside_beam = hypotf(std::max(across - shape.beam_reach, 0.0f), down) - BEAM_THICKNESS;
  return outside + (std::min(outside_beam, GLOW_WIDTH) - outside) * shape.beam;
}

void draw_eye(const Face& face, bool is_left, uint16_t* pixels, int first_row, int row_count) {
  const EyePose& eye = is_left ? face.now.left : face.now.right;
  float closed = is_left ? face.left_closed : face.right_closed;
  float side = is_left ? 1 : -1;  // facing us, the robot's left eye is on our right

  // It stretches the way it moves, spreads a little in a blink, and the eye on the side it looks towards comes closer.
  float rush = 0.014f * (fabsf(face.speed.gaze_y) - fabsf(face.speed.gaze_x));
  rush = std::max(-0.14f, std::min(rush, 0.14f));
  float size = DISC_RADIUS * eye.size * (1 + 0.07f * side * face.now.gaze_x);
  float width = size * (1 - rush + 0.08f * closed) * (1 - 0.05f * face.voice);
  float height = size * eye.stretch * (1 + rush) * (1 + 0.18f * face.voice);

  float reach = std::min(GAZE_REACH, SCREEN_RADIUS - std::max(width, height));
  float center_x = EYE_SIZE / 2 + face.now.gaze_x * reach;
  float center_y = EYE_SIZE / 2 + face.now.gaze_y * reach;

  // The shut lids move to the middle of the screen as they turn into the TV's line.
  center_x += (EYE_SIZE / 2 - center_x) * face.beam;
  center_y += (EYE_SIZE / 2 - SHUT_LINE * height - center_y) * face.beam;

  // The glint shrinks and moves to stay inside whatever the lids leave open, and is gone when they are nearly shut.
  Lids around_glint = lids_at(eye, closed, GLINT_X, side * GLINT_X);
  float glint_top = std::max(around_glint.upper, -0.93f);
  float glint_bottom = std::min(around_glint.lower, 0.93f);
  float glint_radius = std::min(GLINT_RADIUS, 0.25f * (glint_bottom - glint_top) - 0.05f);
  glint_radius *= std::max(1 - eye.arc - eye.scrunch - eye.spiral, 0.0f) * (1 + 0.35f * eye.sparkle);
  float glint_y = std::max(glint_top + 1.6f * glint_radius, std::min(GLINT_Y, glint_bottom - 1.6f * glint_radius));

  // A blink flattens these into the usual line.
  Shape shape = {side, width, height, eye.heart, eye.arc * (1 - closed), eye.scrunch * (1 - closed), eye.spiral,
                 1.3f * face.reaction_age,
                 face.beam, face.beam_width * SCREEN_RADIUS};
  float core_depth = CORE_DEPTH * (1 - 0.6f * std::max({shape.arc, shape.scrunch, shape.spiral}));  // so thin shapes shine as brightly
  float core_scale = 1 / core_depth;

  // Both glints, in pixels.
  float glint_column = center_x + GLINT_X * width - 0.5f, glint_row = center_y + glint_y * height - 0.5f;
  float sparkle_column = center_x - 0.38f * width - 0.5f, sparkle_row = center_y + 0.42f * height - 0.5f;
  float glint_size = glint_radius * width;
  float sparkle_size = 0.14f * eye.sparkle * (1 - closed) * width;

  memset(pixels + first_row * EYE_SIZE, 0, row_count * EYE_SIZE * sizeof(uint16_t));
  if (face.brightness == 0) return;

  Column columns[GRID_POINTS];
  float above[GRID_POINTS], below[GRID_POINTS];  // the grid rows on either side of the pixels being drawn
  for (int point = 0; point < GRID_POINTS; point++) {
    columns[point] = column_at(eye, shape, closed, (point * GRID + 0.5f - center_x) / width);
    below[point] = outside_light(shape, columns[point], (first_row + 0.5f - center_y) / height);
  }

  float band_front = face.breath * (EYE_SIZE + ROLL_TAIL);
  float flicker = SCREEN_LOOK.flicker * clamp01(1 - face.flicker_age / FLICKER_SECONDS);
  float power = face.brightness * (1 - flicker * (0.5f + 0.5f * sinf(45 * face.flicker_age)));

  for (int row = first_row; row < first_row + row_count; row++) {
    if (row % GRID == 0) {
      for (int point = 0; point < GRID_POINTS; point++) {
        above[point] = below[point];
        below[point] = outside_light(shape, columns[point], (row + GRID + 0.5f - center_y) / height);
      }
    }
    float down = (row % GRID) / (float)GRID;

    // The lines and the band belong to the screen, so they stay put while the eye moves behind them.
    float line = SCREEN_LOOK.scan_lines * (0.5f - 0.5f * cosf(2 * PI_F * row / SCREEN_LOOK.line_spacing));
    line *= 1 - 0.7f * face.heat;
    float behind = band_front - row;
    float band = SCREEN_LOOK.roll * (behind < 0 ? clamp01(1 + behind / 10) : clamp01(1 - behind / ROLL_TAIL));
    int wobble = WOBBLE_WIDTH * flicker * sinf(row * 0.35f + 70 * face.flicker_age);
    float row_light = power * (1 + band);
    float whiteness = std::max(0.4f * band, face.heat);
    Color edge = mix(EDGE, WHITE, whiteness), core = mix(CORE, WHITE, whiteness);
    bool has_glint = fabsf(row - glint_row) < glint_size || fabsf(row - sparkle_row) < sparkle_size;

    for (int point = 0; point < GRID_POINTS - 1; point++) {
      float outside = above[point] + (below[point] - above[point]) * down;
      float next = above[point + 1] + (below[point + 1] - above[point + 1]) * down;
      if (outside >= GLOW_WIDTH && next >= GLOW_WIDTH) continue;
      float step = (next - outside) / GRID;

      for (int column = point * GRID; column < (point + 1) * GRID; column++, outside += step) {
        float inside = clamp01(0.5f - outside);
        float glow = 1 - std::max(outside, 0.0f) * (1 / GLOW_WIDTH);
        float light = inside + (1 - inside) * SCREEN_LOOK.glow * glow * glow;

        float depth = clamp01(-outside * core_scale);
        light *= row_light * (1 - line * (1 - 0.4f * depth));  // on a CRT, bright parts bleed over the lines
        light = std::min(light, 1.0f);

        Color color = depth > 0 ? mix(edge, core, depth) : edge;
        if (has_glint && inside > 0) {
          color = mix(color, WHITE, glint_at(column - glint_column, row - glint_row, glint_size));
          color = mix(color, WHITE, glint_at(column - sparkle_column, row - sparkle_row, sparkle_size));
        }
        int wobbled = column + wobble;
        if (wobbled >= 0 && wobbled < EYE_SIZE) pixels[row * EYE_SIZE + wobbled] = to_pixel(color, light, column, row);
      }
    }
  }
}
