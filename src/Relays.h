#pragma once

#include <Arduino.h>

class Relays {
 public:
  void begin();
  void observe(int16_t humidity, int16_t light, int16_t minute, uint32_t now);
  void update(uint32_t now);
  void receive(const char* line);
  void reply(Stream& port);
  void cancelRequest() { request.id = 0; }

 private:
  struct Config {
    uint16_t on;
    uint16_t off;
    char rule;
    char level;
  };
  struct Channel {
    Config config;
    uint32_t until;
    char mode;
    bool output;
    bool automaticOn;
  };
  struct Command {
    uint16_t id, a, b;
    uint8_t channel;
    char action, value;
  };

  Channel channels[2]{};
  Command request{};
  int16_t humidity = -1;
  int16_t light = -1;
  int16_t minute = -1;
  uint32_t sampledAt = 0;
  bool fresh = false;

  static bool load(uint8_t channel, Config& config);
  static bool save(uint8_t channel, const Config& config);
  void drive(uint8_t channel, bool on);
  void setupOutput(uint8_t channel);
  const __FlashStringHelper* apply(const Command& command, uint32_t now);
};
