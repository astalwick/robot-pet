// Runs the face on an ESP32-S3 with two Waveshare 1.28" round screens. Wiring is in README.md.
// Listens on USB serial, one command per line, and answers each with a line of JSON. They are listed in docs/eyes.md.
#include <Arduino.h>
#include <LovyanGFX.hpp>
#include <hal/usb_serial_jtag_ll.h>
#include "face.h"

struct ScreenPins {
  int data, clock, select, command, reset, backlight;
};

#ifdef ARDUINO_XIAO_ESP32S3
// This board has few pins, so the screens share the last two.
const ScreenPins LEFT_PINS = {D0, D1, D2, D3, D4, D5};
const ScreenPins RIGHT_PINS = {D10, D9, D8, D7, D4, D5};
#else
const ScreenPins LEFT_PINS = {9, 10, 11, 12, 13, 14};
const ScreenPins RIGHT_PINS = {4, 5, 6, 7, 15, 16};
#endif
const int STRIP_ROWS = 60;

// One GC9A01 screen on an SPI bus of its own, so both can be sent a picture at once.
class Screen : public lgfx::LGFX_Device {
  lgfx::Bus_SPI bus;
  lgfx::Panel_GC9A01 panel;

 public:
  Screen(spi_host_device_t spi_host, const ScreenPins& pins) {
    auto bus_config = bus.config();
    bus_config.spi_host = spi_host;
    bus_config.freq_write = 40000000;
    bus_config.pin_mosi = pins.data;
    bus_config.pin_miso = -1;  // the screens never talk back
    bus_config.pin_sclk = pins.clock;
    bus_config.pin_dc = pins.command;
    bus.config(bus_config);
    panel.setBus(&bus);

    auto panel_config = panel.config();
    panel_config.pin_cs = pins.select;
    panel_config.pin_rst = -1;  // reset_screens does it, as they may share the pin
    panel_config.panel_width = EYE_SIZE;
    panel_config.panel_height = EYE_SIZE;
    panel_config.invert = true;  // this panel shows negative colours otherwise
    panel_config.readable = false;
    panel.config(panel_config);
    setPanel(&panel);
  }
};

Screen left_screen(SPI2_HOST, LEFT_PINS);
Screen right_screen(SPI3_HOST, RIGHT_PINS);
uint16_t left_pixels[EYE_SIZE * EYE_SIZE];
uint16_t right_pixels[EYE_SIZE * EYE_SIZE];

Face face;
uint32_t last_frame;
TaskHandle_t main_task, right_eye_task;

void reset_screens() {
  pinMode(LEFT_PINS.reset, OUTPUT);
  pinMode(RIGHT_PINS.reset, OUTPUT);
  digitalWrite(LEFT_PINS.reset, LOW);
  digitalWrite(RIGHT_PINS.reset, LOW);
  delay(10);
  digitalWrite(LEFT_PINS.reset, HIGH);
  digitalWrite(RIGHT_PINS.reset, HIGH);
  delay(120);
}

void start_screen(Screen& screen) {
  screen.init();
  screen.startWrite();  // never ended, as nothing else shares the bus
  screen.fillScreen(TFT_BLACK);
}

void light_screens(bool on) {
  digitalWrite(LEFT_PINS.backlight, on);
  digitalWrite(RIGHT_PINS.backlight, on);
}

// Draws each strip while the one before it is being sent. The chip sends at most 32 KB by itself, or 68 rows.
void show_eye(Screen& screen, bool is_left, uint16_t* pixels) {
  for (int row = 0; row < EYE_SIZE; row += STRIP_ROWS) {
    draw_eye(face, is_left, pixels, row, STRIP_ROWS);
    screen.waitDMA();
    screen.pushImageDMA(0, row, EYE_SIZE, STRIP_ROWS, (lgfx::swap565_t*)(pixels + row * EYE_SIZE));
  }
}

// The chip has two cores, so each eye gets its own. This one waits for its turn, draws the right eye, and says so.
void draw_right_eyes(void*) {
  while (true) {
    ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
    show_eye(right_screen, false, right_pixels);
    xTaskNotifyGive(main_task);
  }
}

void read_command() {
  String command = Serial.readStringUntil('\n');
  command.trim();
  float x, y;
  Reaction reaction = find_reaction(command.c_str());
  Expression expression = find_expression(command.c_str());
  if (expression != EXPRESSION_COUNT) {
    set_expression(face, expression);
  } else if (reaction != REACTION_COUNT) {
    react(face, reaction);
  } else if (command == "talking on") {
    set_talking(face, true);
  } else if (command == "talking off") {
    set_talking(face, false);
  } else if (sscanf(command.c_str(), "look %f %f", &x, &y) == 2) {
    look(face, x, y);
  } else if (command == "sleep") {
    fall_asleep(face);
  } else if (command == "wake") {
    wake_up(face);
  } else if (command != "status") {
    Serial.println("{\"ok\": false, \"error\": \"unknown command\"}");
    return;
  }
  Serial.printf("{\"ok\": true, \"expression\": \"%s\", \"talking\": %s, \"awake\": %s}\n",
                EXPRESSIONS[face.expression].name, face.talking ? "true" : "false", face.awake ? "true" : "false");
}

void setup() {
  Serial.begin(115200);
#ifdef ARDUINO_XIAO_ESP32S3
  // This board reads USB itself. A command sent while it was starting up is still waiting, and blocks all later ones.
  uint8_t unread[64];
  usb_serial_jtag_ll_read_rxfifo(unread, sizeof(unread));
#endif
  srand(esp_random());
  pinMode(LEFT_PINS.backlight, OUTPUT);
  pinMode(RIGHT_PINS.backlight, OUTPUT);
  reset_screens();
  start_screen(left_screen);
  start_screen(right_screen);
  start_face(face);
  last_frame = micros();
  main_task = xTaskGetCurrentTaskHandle();
  xTaskCreatePinnedToCore(draw_right_eyes, "right eye", 8192, nullptr, 1, &right_eye_task, 0);
}

void loop() {
  if (Serial.available()) read_command();

  uint32_t now = micros();
  update_face(face, (now - last_frame) / 1e6f);
  last_frame = now;
  light_screens(face.brightness > 0);  // black still glows a little with the light on
  if (face.brightness == 0) {  // asleep, so save power
    delay(50);
    return;
  }

  xTaskNotifyGive(right_eye_task);
  show_eye(left_screen, true, left_pixels);
  ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
}
