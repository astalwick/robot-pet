// How the face moves. Every number is pulled towards the current expression by a spring,
// so any expression flows into any other, even halfway through a change.
// Blinks, glances and gestures on random timers keep it alive in between.
#include "face.h"
#include <math.h>
#include <stdlib.h>
#include <utility>

const float PI_F = 3.14159265f;
const float LONGEST_STEP = 0.005f;  // seconds. The springs need small steps to stay stable.

static float random_between(float low, float high) {
  return low + (high - low) * rand() / (float)RAND_MAX;
}

static float random_wait(float average_seconds) {
  return average_seconds * random_between(0.5f, 1.5f);
}

// Rises from 0 to 1 and back over the given time, then stays at 0.
static float swell(float age, float seconds) {
  return age > 0 && age < seconds ? sinf(PI_F * age / seconds) : 0;
}

static float bounce(float age, float seconds, int times) {
  return age < seconds ? fabsf(sinf(PI_F * times * age / seconds)) : 0;
}

static void spring(float& value, float& speed, float target, float quickness, float damping, float seconds) {
  speed += ((target - value) * quickness - 2 * damping * speed) * quickness * seconds;
  value += speed * seconds;
}

static void spring_eye(EyePose& eye, EyePose& speed, const EyePose& target, float seconds) {
  for (const EyeSetting& setting : EYE_SETTINGS)
    spring(eye.*setting.value, speed.*setting.value, target.*setting.value,
           setting.quickness, setting.damping, seconds);
}

static void start_blink(Face& face, bool winking) {
  face.blink_age = 0;
  face.winking = winking;
  face.next_blink = random_wait(EXPRESSIONS[face.expression].idle.blink_every);
}

static void start_gesture(Face& face) {
  face.gesture_age = 0;
  face.mirrored = !face.mirrored;
  face.next_gesture = random_wait(EXPRESSIONS[face.expression].idle.gesture_every);
  if (face.expression == PLAYFUL) start_blink(face, true);
}

static void glance(Face& face) {
  const Idle& idle = EXPRESSIONS[face.expression].idle;
  bool back_to_center = rand() % 3 == 0;
  face.glance_x = back_to_center ? 0 : random_between(-idle.glance_x, idle.glance_x);
  face.glance_y = back_to_center ? 0 : random_between(-idle.glance_y, idle.glance_y);
  face.next_glance = random_wait(idle.glance_every);
}

static void adjust_lids(FacePose& pose, float upper, float lower) {
  pose.left.upper_lid += upper;
  pose.right.upper_lid += upper;
  pose.left.lower_lid += lower;
  pose.right.lower_lid += lower;
}

static void adjust_size(FacePose& pose, float size, float stretch) {
  pose.left.size += size;
  pose.right.size += size;
  pose.left.stretch += stretch;
  pose.right.stretch += stretch;
}

// Each expression's signature move. It plays on arrival, then again every so often.
static void gesture(const Face& face, FacePose& pose) {
  float age = face.gesture_age;
  switch (face.expression) {
    case HAPPY:  // two little hops
      pose.gaze_y -= 0.35f * bounce(age, 0.7f, 2);
      break;
    case EXCITED:  // bigger hops, stretching on the way up
      pose.gaze_y -= 0.55f * bounce(age, 0.9f, 3);
      adjust_size(pose, 0, 0.15f * bounce(age, 0.9f, 3));
      break;
    case LAUGHING:  // shakes with giggles, then relaxes into happy arcs to catch its breath
      pose.gaze_y -= 0.7f * bounce(age, 1.1f, 5);
      if (age > 1.2f && age < 2.0f) {
        pose.left.scrunch = pose.right.scrunch = 0;
        pose.left.arc = pose.right.arc = 1;
      }
      break;
    case LOVING:  // a heartbeat
      adjust_size(pose, 0.22f * swell(age, 0.25f) + 0.15f * swell(age - 0.30f, 0.25f), 0);
      break;
    case LISTENING:  // a small nod
      pose.gaze_y += 0.35f * swell(age, 0.5f);
      break;
    case THINKING:  // a squint as the eyes cross to the other side
      adjust_lids(pose, 0.12f * swell(age, 1.5f), 0.15f * swell(age, 1.5f));
      break;
    case CONFUSED:  // looks from one thing to another and back
      if (age < 1.0f) pose.gaze_x += sinf(4 * PI_F * age) > 0 ? 0.5f : -0.5f;
      break;
    case SURPRISED:  // snaps extra wide, then settles
      if (age < 0.6f) adjust_size(pose, 0.15f, 0.08f);
      break;
    case SCARED:  // flinches
      adjust_lids(pose, 0.40f * swell(age - 0.6f, 0.35f), 0.40f * swell(age - 0.6f, 0.35f));
      break;
    case SAD:  // sighs
      adjust_lids(pose, 0.18f * swell(age, 2.5f), 0);
      pose.gaze_y += 0.25f * swell(age, 2.5f);
      break;
    case ANGRY:  // glares harder
      adjust_lids(pose, 0.10f * swell(age, 1.4f), 0.25f * swell(age, 1.4f));
      break;
    case ANNOYED:  // rolls its eyes
      if (age < 1.2f) {
        pose.gaze_x -= 0.8f * cosf(PI_F * age / 1.2f);
        pose.gaze_y -= sinf(PI_F * age / 1.2f);
        adjust_lids(pose, -0.25f * swell(age, 1.2f), 0);
      }
      break;
    case SUSPICIOUS:  // scans slowly from side to side
      if (age < 4.0f) pose.gaze_x += 0.8f * sinf(2 * PI_F * age / 4.0f);
      break;
    case SLEEPY:  // nods off, then jerks awake
      if (age < 3.5f) {
        adjust_lids(pose, 0.40f * age / 3.5f, 0.20f * age / 3.5f);
        pose.gaze_y += 0.30f * age / 3.5f;
      } else if (age < 4.2f) {
        adjust_lids(pose, -0.35f, 0);
      }
      break;
    default:  // neutral, curious and playful only need the blinks, glances and side swaps
      break;
  }
}

static FacePose target_pose(const Face& face) {
  FacePose pose = EXPRESSIONS[face.expression].pose;
  if (face.mirrored) {
    std::swap(pose.left, pose.right);
    pose.gaze_x = -pose.gaze_x;
  }
  adjust_size(pose, 0.02f * sinf(2 * PI_F * face.breath), 0);
  pose.gaze_x += face.look_x + face.glance_x;
  pose.gaze_y += face.look_y + face.glance_y;
  gesture(face, pose);

  // draw_eye() keeps the disc on the screen for any gaze up to 1.
  float distance = hypotf(pose.gaze_x, pose.gaze_y);
  if (distance > 1) {
    pose.gaze_x /= distance;
    pose.gaze_y /= distance;
  }
  return pose;
}

// Lids close quickly and open slowly.
static float blink_closed(float age, float seconds) {
  float progress = age / seconds;
  if (progress >= 1) return 0;
  float closed = progress < 0.35f ? progress / 0.35f : (1 - progress) / 0.65f;
  return closed * closed * (3 - 2 * closed);
}

static void step_face(Face& face, float seconds) {
  const Idle& idle = EXPRESSIONS[face.expression].idle;

  face.blink_age += seconds;
  face.gesture_age += seconds;
  face.flicker_age += seconds;
  face.breath = fmodf(face.breath + seconds / 4, 1);
  if ((face.next_blink -= seconds) < 0) start_blink(face, false);
  if ((face.next_glance -= seconds) < 0) {
    glance(face);
    if (fabsf(face.glance_x) > 0.4f && face.blink_age > 1) start_blink(face, false);  // as eyes do on a big move
  }
  if ((face.next_gesture -= seconds) < 0) start_gesture(face);

  if (face.expression == SCARED) {  // trembling
    face.speed.gaze_x += random_between(-0.5f, 0.5f);
    face.speed.gaze_y += random_between(-0.3f, 0.3f);
  }

  FacePose target = target_pose(face);
  spring_eye(face.now.left, face.speed.left, target.left, seconds);
  spring_eye(face.now.right, face.speed.right, target.right, seconds);
  spring(face.now.gaze_x, face.speed.gaze_x, target.gaze_x, idle.gaze_quickness, 0.9f, seconds);
  spring(face.now.gaze_y, face.speed.gaze_y, target.gaze_y, idle.gaze_quickness, 0.9f, seconds);

  // A wink closes whichever eye is already half shut.
  float closed = blink_closed(face.blink_age, face.winking ? 0.5f : idle.blink_seconds);
  face.left_closed = face.winking && !face.mirrored ? 0 : closed;
  face.right_closed = face.winking && face.mirrored ? 0 : closed;
}

void start_face(Face& face) {
  face = Face();
  face.now = EXPRESSIONS[NEUTRAL].pose;
  start_blink(face, false);
  start_gesture(face);
  glance(face);
}

void set_expression(Face& face, Expression expression) {
  if (expression == face.expression) return;
  face.expression = expression;
  face.flicker_age = 0;
  // A blink hides the change, except when the eyes should snap open.
  if (expression != SURPRISED && expression != SCARED) start_blink(face, false);
  start_gesture(face);
  glance(face);
}

void look(Face& face, float x, float y) {
  face.look_x = x;
  face.look_y = y;
}

void update_face(Face& face, float seconds) {
  int steps = ceilf(seconds / LONGEST_STEP);
  for (int step = 0; step < steps; step++) step_face(face, seconds / steps);
}
