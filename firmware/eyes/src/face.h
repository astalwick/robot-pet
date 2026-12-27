// The robot's face: two eyes that ease between expressions and never sit quite still.
// This is plain C++ with no hardware in it, so the Mac viewer and the ESP32 run the same code.
#pragma once
#include <stdint.h>

enum Expression {
  NEUTRAL, HAPPY, EXCITED, LAUGHING, LOVING, PLAYFUL, CURIOUS, LISTENING, THINKING,
  CONFUSED, SURPRISED, SCARED, SAD, ANGRY, ANNOYED, SUSPICIOUS, SLEEPY,
  EMBARRASSED, PLEADING, PROUD, BORED,
  EXPRESSION_COUNT
};

// These play once, then the current expression carries on.
enum Reaction { NO_REACTION, YES, NO, CELEBRATE, DIZZY, REACTION_COUNT };

// The shape of one eye: a glowing disc, cut into by black lids that travel with it.
struct EyePose {
  float size;       // 1 is the 17 mm disc in the head's CAD
  float stretch;    // height against width, above 1 is taller
  float upper_lid;  // 0 is wide open, 1 is shut
  float lower_lid;  // 0 is out of sight, 1 is halfway up, above that leaves an arc
  float tilt;       // above 0 the outer corner droops (sad), below 0 the inner one does (angry)
  float arch;       // how rounded the upper lid is, 0 is flat
  float smile;      // lower lid: above 0 bulges up like a smile, below 0 curves like a cup
  float heart;      // 0 is a disc, 1 is a heart
  float arc;        // 0 is a disc, 1 is a thick happy arc
  float scrunch;    // 0 is a disc, 1 is scrunched shut, like > <
  float sparkle;    // 0 is the one glint, 1 is a bigger one and a second below it
  float spiral;     // 0 is a disc, 1 is a dizzy spiral
};

struct FacePose {
  EyePose left, right;   // the robot's own left and right
  float gaze_x, gaze_y;  // -1 to 1. Right on screen and down are positive.
};

// How an expression passes the time. The "every" values are average seconds.
struct Idle {
  float blink_every, blink_seconds;
  float glance_every, glance_x, glance_y;  // how often it looks around, and how far
  float gesture_every;                     // its signature move, see gesture() in face.cpp
  float gaze_quickness;                    // high darts, low drifts
};

struct ExpressionStyle {
  const char* name;
  FacePose pose;
  Idle idle;
};

// Not const, so the viewer's sliders can tune it live.
extern ExpressionStyle EXPRESSIONS[EXPRESSION_COUNT];

struct ReactionStyle {
  const char* name;
  float seconds;
};

extern const ReactionStyle REACTIONS[REACTION_COUNT];

// What each number in an EyePose is called, its slider range, and how it moves.
struct EyeSetting {
  const char* name;
  float EyePose::*value;
  float lowest, highest;
  float quickness;  // how fast it reaches a new pose
  float damping;    // 1 settles smoothly, lower overshoots a little
};

const int EYE_SETTING_COUNT = 12;
extern const EyeSetting EYE_SETTINGS[EYE_SETTING_COUNT];

struct Face {
  Expression expression;
  float look_x, look_y;  // where the robot wants to look, on top of the expression

  FacePose now;    // what is on screen
  FacePose speed;  // how fast each part of it is moving
  float left_closed, right_closed;  // blinking, 0 to 1

  float blink_age, next_blink;
  float glance_x, glance_y, next_glance;
  float gesture_age, next_gesture;
  float breath;       // 0 to 1, round and round
  float flicker_age;  // since the expression changed
  bool winking;       // this blink is one eye only
  bool mirrored;      // lopsided expressions swap sides with every gesture

  Reaction reaction;
  float reaction_age;  // keeps counting after it ends

  bool talking;
  float talking_age;
  float voice;  // how open a mouth would be right now, 0 to 1

  bool awake;        // goes false as soon as it starts to fall asleep
  float awake_age;   // since it began to wake up or fall asleep
  float brightness;  // 0 is a dark screen
  float beam;        // 0 is an eye, 1 is the line an old TV draws as it switches on and off
  float beam_width;  // 0 is a dot, 1 is right across the screen
  float heat;        // 0 is the usual colours, 1 is white
};

void start_face(Face& face);  // it starts by waking up
void wake_up(Face& face);
void fall_asleep(Face& face);  // it stays dark until wake_up, but still remembers its expression
void set_expression(Face& face, Expression expression);
void react(Face& face, Reaction reaction);
void set_talking(Face& face, bool talking);  // on top of any expression
void look(Face& face, float x, float y);
void update_face(Face& face, float seconds);

// Returns EXPRESSION_COUNT if there is no expression with that name.
Expression find_expression(const char* name);
// Returns REACTION_COUNT if there is no reaction with that name.
Reaction find_reaction(const char* name);

// How much the screens look like an old CRT. All but the spacing go from 0, off, to 1.
struct ScreenLook {
  float glow;
  float scan_lines, line_spacing;  // how dark the lines are, and the pixels between them
  float roll;                      // a bright band sliding down the screen
  float flicker;                   // dips and wobbles when the expression changes
};

// Not const, so the viewer can tune it live.
extern ScreenLook SCREEN_LOOK;

// Draws one eye as EYE_SIZE x EYE_SIZE RGB565 pixels, high byte first, as the screens want them.
const int EYE_SIZE = 240;
// It can also draw just some of the rows. The first one has to be a multiple of 4.
void draw_eye(const Face& face, bool is_left, uint16_t* pixels, int first_row = 0, int row_count = EYE_SIZE);
