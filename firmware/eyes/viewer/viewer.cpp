// The Mac viewer: Bloop's head to scale, running the same face code as the ESP32.
// Click an expression to flow into it, drag sliders to tune it, then copy the row into expressions.cpp.
#include <SDL.h>
#include <fcntl.h>
#include <glob.h>
#include <stdio.h>
#include <stdlib.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>
#include "face.h"
#include "imgui.h"
#include "imgui_impl_sdl2.h"
#include "imgui_impl_sdlrenderer2.h"

// Millimetres, from the head's CAD (artifacts/bloop-text2cad/src/dims.py).
const float HEAD_WIDTH = 108, HEAD_HEIGHT = 58, HEAD_CORNER = 18;
const float SHELL_EDGE = 3.1f;
const float EYE_SPACING = 55;
const float WINDOW_RADIUS = 16.6f;
const float SCREEN_RADIUS = 16.2f;
const float CAMERA_RADIUS = 7;

const float SCALE = EYE_SIZE / (2 * SCREEN_RADIUS);  // pixels per mm, so one screen pixel is one pixel here
const ImVec2 HEAD_CENTER(430, 245);
const int WINDOW_WIDTH = 1240, WINDOW_HEIGHT = 780;

const ImU32 SHELL_COLOR = IM_COL32(0x9a, 0x9d, 0xa2, 255);
const ImU32 FACEPLATE_COLOR = IM_COL32(0x23, 0x24, 0x27, 255);
const ImU32 LCD_COLOR = IM_COL32(0x08, 0x09, 0x0a, 255);
const ImU32 LENS_COLOR = IM_COL32(0x2a, 0x33, 0x44, 255);

void draw_box(float inset) {
  ImVec2 half((HEAD_WIDTH / 2 - inset) * SCALE, (HEAD_HEIGHT / 2 - inset) * SCALE);
  ImGui::GetBackgroundDrawList()->AddRectFilled(
      ImVec2(HEAD_CENTER.x - half.x, HEAD_CENTER.y - half.y), ImVec2(HEAD_CENTER.x + half.x, HEAD_CENTER.y + half.y),
      inset == 0 ? SHELL_COLOR : FACEPLATE_COLOR, (HEAD_CORNER - inset) * SCALE);
}

void draw_circle(float x, float radius, ImU32 color) {
  ImGui::GetBackgroundDrawList()->AddCircleFilled(ImVec2(HEAD_CENTER.x + x * SCALE, HEAD_CENTER.y), radius * SCALE, color, 96);
}

// The robot faces us, so its left eye is on our right.
void draw_screen(const Face& face, bool is_left, SDL_Texture* texture) {
  static uint16_t pixels[EYE_SIZE * EYE_SIZE];
  draw_eye(face, is_left, pixels);
  for (uint16_t& pixel : pixels) pixel = __builtin_bswap16(pixel);
  SDL_UpdateTexture(texture, nullptr, pixels, EYE_SIZE * sizeof(uint16_t));

  float x = is_left ? EYE_SPACING / 2 : -EYE_SPACING / 2;
  draw_circle(x, WINDOW_RADIUS, LCD_COLOR);
  ImVec2 center(HEAD_CENTER.x + x * SCALE, HEAD_CENTER.y);
  const float half = EYE_SIZE / 2;
  ImGui::GetBackgroundDrawList()->AddImageRounded(
      (ImTextureID)(intptr_t)texture, ImVec2(center.x - half, center.y - half), ImVec2(center.x + half, center.y + half),
      ImVec2(0, 0), ImVec2(1, 1), IM_COL32_WHITE, half);
}

void draw_head(const Face& face, SDL_Texture* left_texture, SDL_Texture* right_texture) {
  draw_box(0);
  draw_box(SHELL_EDGE);
  draw_screen(face, true, left_texture);
  draw_screen(face, false, right_texture);
  draw_circle(0, CAMERA_RADIUS + 1, LCD_COLOR);
  draw_circle(0, CAMERA_RADIUS / 2, LENS_COLOR);
}

void eye_sliders(EyePose& eye) {
  for (const EyeSetting& setting : EYE_SETTINGS)
    ImGui::SliderFloat(setting.name, &(eye.*setting.value), setting.lowest, setting.highest, "%.2f");
}

int print_eye(char* text, size_t size, const EyePose& eye) {
  return snprintf(text, size, "{%.2f, %.2f, %.2f, %.2f, %5.2f, %.2f, %5.2f, %g, %g, %g, %g}", eye.size, eye.stretch,
                  eye.upper_lid, eye.lower_lid, eye.tilt, eye.arch, eye.smile, eye.heart, eye.arc, eye.scrunch,
                  eye.sparkle);
}

// Copies an expression as a row for expressions.cpp.
void copy_row(const ExpressionStyle& style) {
  char left[100], right[100], row[500];
  print_eye(left, sizeof(left), style.pose.left);
  print_eye(right, sizeof(right), style.pose.right);
  const Idle& idle = style.idle;
  snprintf(row, sizeof(row), "  {\"%s\",\n    {%s, %s, %.2f, %.2f},\n    {%.1f, %.2f, %.1f, %.2f, %.2f, %.1f, %g}},\n",
           style.name, left, right, style.pose.gaze_x, style.pose.gaze_y, idle.blink_every, idle.blink_seconds,
           idle.glance_every, idle.glance_x, idle.glance_y, idle.gesture_every, idle.gaze_quickness);
  ImGui::SetClipboardText(row);
}

// Returns -1 if the ESP32 isn't plugged in.
int open_board() {
  glob_t ports;
  glob("/dev/cu.usb{serial,modem}*", GLOB_BRACE, nullptr, &ports);  // the big board, the small one
  int board = ports.gl_pathc > 0 ? open(ports.gl_pathv[0], O_RDWR | O_NOCTTY | O_NONBLOCK) : -1;
  globfree(&ports);
  if (board < 0) return -1;

  termios settings;
  tcgetattr(board, &settings);
  cfmakeraw(&settings);
  cfsetspeed(&settings, B115200);
  tcsetattr(board, TCSANOW, &settings);
  return board;
}

// Keeps the ESP32 on the same expression as the viewer, awake or asleep. It can be plugged in at any time.
void update_board(const Face& face) {
  static int board = -1;
  static Expression sent = EXPRESSION_COUNT;
  static bool sent_awake;
  static float next_try = 0;

  next_try -= ImGui::GetIO().DeltaTime;
  if (board < 0 && next_try < 0) {
    board = open_board();
    sent = EXPRESSION_COUNT;
    next_try = 1;
  }
  if (board >= 0 && (face.expression != sent || face.awake != sent_awake)) {
    sent = face.expression;
    sent_awake = face.awake;
    if (dprintf(board, "%s\n%s\n", EXPRESSIONS[sent].name, sent_awake ? "wake" : "sleep") < 0) {  // unplugged
      close(board);
      board = -1;
    }
  }
  ImGui::TextDisabled(board < 0 ? "No board plugged in" : "The board follows along");
}

void expression_buttons(Face& face) {
  static bool follow_mouse = false, wander = false;
  static float next_wander = 0;

  ImGui::SetNextWindowPos(ImVec2(20, 500));
  ImGui::SetNextWindowSize(ImVec2(820, 260));
  ImGui::Begin("Expressions", nullptr, ImGuiWindowFlags_NoDecoration);
  for (int index = 0; index < EXPRESSION_COUNT; index++) {
    bool is_current = index == face.expression;
    if (is_current) ImGui::PushStyleColor(ImGuiCol_Button, IM_COL32(0x1b, 0x8f, 0x9c, 255));
    if (ImGui::Button(EXPRESSIONS[index].name, ImVec2(127, 40))) set_expression(face, (Expression)index);
    if (is_current) ImGui::PopStyleColor();
    if (index % 6 != 5) ImGui::SameLine();
  }
  if (ImGui::Button(face.awake ? "Fall asleep" : "Wake up", ImVec2(127, 40)))
    face.awake ? fall_asleep(face) : wake_up(face);

  ImGui::Checkbox("Eyes follow the mouse", &follow_mouse);
  ImGui::SameLine();
  ImGui::Checkbox("Wander between expressions", &wander);
  ImGui::SameLine(530);
  update_board(face);

  ImGui::SeparatorText("Screen");
  ImGui::PushItemWidth(150);
  ImGui::SliderFloat("glow", &SCREEN_LOOK.glow, 0, 1, "%.2f");
  ImGui::SameLine(270);
  ImGui::SliderFloat("roll", &SCREEN_LOOK.roll, 0, 1, "%.2f");
  ImGui::SameLine(530);
  ImGui::SliderFloat("flicker", &SCREEN_LOOK.flicker, 0, 1, "%.2f");
  ImGui::SliderFloat("scan lines", &SCREEN_LOOK.scan_lines, 0, 1, "%.2f");
  ImGui::SameLine(270);
  ImGui::SliderFloat("line spacing", &SCREEN_LOOK.line_spacing, 3, 14, "%.0f px");
  ImGui::PopItemWidth();
  ImGui::End();

  ImVec2 mouse = ImGui::GetIO().MousePos;
  if (follow_mouse && ImGui::IsMousePosValid())
    look(face, (mouse.x - HEAD_CENTER.x) / 400, (mouse.y - HEAD_CENTER.y) / 250);
  else
    look(face, 0, 0);

  next_wander -= ImGui::GetIO().DeltaTime;
  if (wander && next_wander < 0) {
    set_expression(face, (Expression)(rand() % EXPRESSION_COUNT));
    next_wander = 2 + rand() % 5;
  }
}

void tuning_sliders(ExpressionStyle& style) {
  static bool same_for_both = false;

  ImGui::SetNextWindowPos(ImVec2(860, 20));
  ImGui::SetNextWindowSize(ImVec2(360, 740));
  ImGui::Begin("Tuning", nullptr, ImGuiWindowFlags_NoDecoration);
  ImGui::PushStyleVar(ImGuiStyleVar_ItemSpacing, ImVec2(8, 1));
  ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(4, 2));
  ImGui::PushItemWidth(210);
  ImGui::Text("Tuning: %s", style.name);
  ImGui::SameLine(220);
  if (ImGui::Button("Copy")) copy_row(style);

  ImGui::SeparatorText("Robot's left eye (on our right)");
  ImGui::PushID("left");
  eye_sliders(style.pose.left);
  ImGui::PopID();
  ImGui::Checkbox("Same for both eyes", &same_for_both);
  if (same_for_both) style.pose.right = style.pose.left;

  ImGui::SeparatorText("Robot's right eye");
  ImGui::PushID("right");
  eye_sliders(style.pose.right);
  ImGui::PopID();

  ImGui::SeparatorText("Resting gaze");
  ImGui::SliderFloat("gaze x", &style.pose.gaze_x, -1, 1, "%.2f");
  ImGui::SliderFloat("gaze y", &style.pose.gaze_y, -1, 1, "%.2f");

  ImGui::SeparatorText("Idling");
  ImGui::SliderFloat("blink every", &style.idle.blink_every, 0.5f, 10, "%.1f s");
  ImGui::SliderFloat("blink takes", &style.idle.blink_seconds, 0.1f, 1.5f, "%.2f s");
  ImGui::SliderFloat("glance every", &style.idle.glance_every, 0.5f, 10, "%.1f s");
  ImGui::SliderFloat("glance x", &style.idle.glance_x, 0, 1, "%.2f");
  ImGui::SliderFloat("glance y", &style.idle.glance_y, 0, 1, "%.2f");
  ImGui::SliderFloat("gesture every", &style.idle.gesture_every, 1, 12, "%.1f s");
  ImGui::SliderFloat("gaze speed", &style.idle.gaze_quickness, 2, 45, "%.0f");
  ImGui::PopItemWidth();
  ImGui::PopStyleVar(2);
  ImGui::End();
}

SDL_Texture* make_screen_texture(SDL_Renderer* renderer) {
  return SDL_CreateTexture(renderer, SDL_PIXELFORMAT_RGB565, SDL_TEXTUREACCESS_STREAMING, EYE_SIZE, EYE_SIZE);
}

int main() {
  SDL_Init(SDL_INIT_VIDEO);
  SDL_Window* window = SDL_CreateWindow("Bloop's eyes", SDL_WINDOWPOS_CENTERED, SDL_WINDOWPOS_CENTERED,
                                        WINDOW_WIDTH, WINDOW_HEIGHT, 0);
  SDL_Renderer* renderer = SDL_CreateRenderer(window, -1, SDL_RENDERER_PRESENTVSYNC);
  SDL_Texture* left_texture = make_screen_texture(renderer);
  SDL_Texture* right_texture = make_screen_texture(renderer);

  ImGui::CreateContext();
  ImGui::GetIO().IniFilename = nullptr;
  ImGui_ImplSDL2_InitForSDLRenderer(window, renderer);
  ImGui_ImplSDLRenderer2_Init(renderer);

  srand(time(nullptr));
  Face face;
  start_face(face);

  bool running = true;
  while (running) {
    SDL_Event event;
    while (SDL_PollEvent(&event)) {
      ImGui_ImplSDL2_ProcessEvent(&event);
      if (event.type == SDL_QUIT) running = false;
    }

    ImGui_ImplSDLRenderer2_NewFrame();
    ImGui_ImplSDL2_NewFrame();
    ImGui::NewFrame();

    expression_buttons(face);
    tuning_sliders(EXPRESSIONS[face.expression]);
    update_face(face, ImGui::GetIO().DeltaTime);
    draw_head(face, left_texture, right_texture);

    ImGui::Render();
    SDL_SetRenderDrawColor(renderer, 0x63, 0x67, 0x6b, 255);
    SDL_RenderClear(renderer);
    ImGui_ImplSDLRenderer2_RenderDrawData(ImGui::GetDrawData(), renderer);
    SDL_RenderPresent(renderer);
  }
  SDL_Quit();
}
