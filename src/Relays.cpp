#include "Relays.h"

#include <EEPROM.h>
#include <avr/pgmspace.h>
#include <util/crc16.h>

namespace {
constexpr uint8_t relayPins[] = {6, 7};
constexpr uint32_t staleAfter = 30000;
constexpr int ruleBase = 32;  // Boot counter uses EEPROM bytes 0..17.
constexpr uint8_t ruleVersion = 0xB1;

struct Slot {
  uint16_t generation, on, off;
  char rule, level;
  uint8_t crc, mark;
};

bool validTime(uint16_t hhmm) {
  return hhmm < 2400 && hhmm % 100 < 60;
}

bool validRule(char rule, uint16_t on, uint16_t off) {
  switch (rule) {
    case 'X': return on == 0 && off == 0;
    case 'H': return on <= 100 && off <= on;
    case 'B': return on <= 1023 && off <= on;
    case 'L': return off <= 1023 && on < off;
    case 'S': return validTime(on) && validTime(off) && on != off;
    default: return false;
  }
}

uint8_t checksum(const Slot& slot) {
  const auto* bytes = reinterpret_cast<const uint8_t*>(&slot);
  uint8_t crc = ruleVersion;
  for (uint8_t i = 0; i < offsetof(Slot, crc); ++i) crc = _crc_ibutton_update(crc, bytes[i]);
  return crc;
}

bool valid(const Slot& slot) {
  return slot.mark == ruleVersion && slot.crc == checksum(slot) &&
         (slot.level == '0' || slot.level == '1' || slot.level == '?') && validRule(slot.rule, slot.on, slot.off);
}

int slotAddress(uint8_t channel, uint8_t slot) {
  return ruleBase + (channel * 2 + slot) * sizeof(Slot);
}

int8_t latestSlot(uint8_t channel, Slot& latest) {
  Slot other;
  EEPROM.get(slotAddress(channel, 0), latest);
  EEPROM.get(slotAddress(channel, 1), other);
  const bool first = valid(latest);
  if (valid(other) && (!first || static_cast<int16_t>(other.generation - latest.generation) > 0)) {
    latest = other;
    return 1;
  }
  return first ? 0 : -1;
}

bool number(const char*& p, uint16_t& value) {
  if (*p < '0' || *p > '9') return false;
  value = 0;
  do {
    const uint8_t digit = *p++ - '0';
    if (value > 6553 || (value == 6553 && digit > 5)) return false;
    value = value * 10 + digit;
  } while (*p >= '0' && *p <= '9');
  return true;
}

bool colon(const char*& p) {
  if (*p != ':') return false;
  ++p;
  return true;
}

uint16_t toMinutes(uint16_t hhmm) {
  return (hhmm / 100) * 60 + hhmm % 100;
}
}  // namespace

bool Relays::load(uint8_t channel, Config& config) {
  Slot slot;
  if (latestSlot(channel, slot) < 0) return false;
  config = {slot.on, slot.off, slot.rule, slot.level};
  return true;
}

bool Relays::save(uint8_t channel, const Config& config) {
  Slot old;
  const int8_t latest = latestSlot(channel, old);
  if (latest >= 0 && old.on == config.on && old.off == config.off &&
      old.rule == config.rule && old.level == config.level) return true;

  Slot next{static_cast<uint16_t>(latest < 0 ? 0 : old.generation + 1),
            config.on, config.off, config.rule, config.level, 0, 0};
  next.crc = checksum(next);
  const int address = slotAddress(channel, latest == 0 ? 1 : 0);
  EEPROM.update(address + offsetof(Slot, mark), 0);
  EEPROM.put(address, next);
  EEPROM.update(address + offsetof(Slot, mark), ruleVersion);
  EEPROM.get(address, next);
  return valid(next);
}

void Relays::setupOutput(uint8_t channel) {
  Channel& relay = channels[channel];
  digitalWrite(relayPins[channel], relay.config.level == '0' ? HIGH : LOW);
  pinMode(relayPins[channel], OUTPUT);
  relay.output = false;
}

void Relays::begin() {
  for (uint8_t i = 0; i < 2; ++i) {
    Channel& relay = channels[i];
    relay.mode = 'A';
    if (!load(i, relay.config)) relay.config = {0, 0, 'X', '?'};
    if (relay.config.level != '?') setupOutput(i);
  }
}

void Relays::drive(uint8_t channel, bool on) {
  Channel& relay = channels[channel];
  if (relay.config.level == '?' || relay.output == on) return;
  digitalWrite(relayPins[channel], on == (relay.config.level == '1') ? HIGH : LOW);
  relay.output = on;
}

void Relays::observe(int16_t h, int16_t l, int16_t m, uint32_t now) {
  humidity = h;
  light = l;
  minute = m;
  sampledAt = now;
  fresh = true;
  update(now);
}

void Relays::update(uint32_t now) {
  if (fresh && now - sampledAt >= staleAfter) fresh = false;
  for (uint8_t i = 0; i < 2; ++i) {
    Channel& relay = channels[i];
    if (relay.mode == 'M' && static_cast<int32_t>(now - relay.until) >= 0) relay.mode = 'A';
    const Config& cfg = relay.config;
    bool on = false;
    if (fresh) {
      if (cfg.rule == 'H' && humidity >= 0) {
        const int16_t threshold = cfg.on * 10;
        on = humidity > threshold || (cfg.on != cfg.off && humidity == threshold) ||
             (relay.automaticOn && humidity > static_cast<int16_t>(cfg.off * 10));
      } else if (cfg.rule == 'B' && light >= 0) {
        on = light > static_cast<int16_t>(cfg.on) ||
             (relay.automaticOn && light > static_cast<int16_t>(cfg.off));
      } else if (cfg.rule == 'L' && light >= 0) {
        on = light <= static_cast<int16_t>(cfg.on) ||
             (relay.automaticOn && light < static_cast<int16_t>(cfg.off));
      } else if (cfg.rule == 'S' && minute >= 0) {
        const int16_t start = toMinutes(cfg.on);
        const int16_t end = toMinutes(cfg.off);
        on = start < end ? minute >= start && minute < end : minute >= start || minute < end;
      }
    }
    relay.automaticOn = on;
    drive(i, relay.mode == 'M' || (relay.mode == 'A' && on));
  }
}

void Relays::receive(const char* line) {
  const char* p = line + 3;  // RC:
  uint16_t id, channel;
  if (!number(p, id) || id == 0) return;
  if (request.id != 0) return;  // One outstanding command, retry using the same ID.
  request = {id, 0, 0, 0, '?', 0};
  if (!colon(p) || !number(p, channel) || channel < 1 || channel > 2 || !colon(p) || !*p) return;
  request.channel = channel - 1;
  const char action = *p++;
  switch (action) {
    case 'G':  // Get
    case 'A':  // Automatic
    case 'O':  // Off until Auto or reset
      break;
    case 'P':  // Set active level
      if (!colon(p) || (*p != '0' && *p != '1')) return;
      request.value = *p++;
      break;
    case 'M':  // Manual for N seconds
      if (!colon(p) || !number(p, request.a) || request.a == 0 || request.a > 3600) return;
      break;
    case 'S':  // Save a rule, including X to clear it
      if (!colon(p) || !*p) return;
      request.value = *p++;
      if (!colon(p) || !number(p, request.a) || !colon(p) || !number(p, request.b) ||
          !validRule(request.value, request.a, request.b)) return;
      break;
    default:
      return;
  }
  if (*p == '\0') request.action = action;
}

const __FlashStringHelper* Relays::apply(const Command& cmd, uint32_t now) {
  if (cmd.action == '?') return F("ARG");
  Channel& relay = channels[cmd.channel];
  Config next = relay.config;
  if (cmd.action == 'G') return nullptr;
  if (cmd.action == 'P') {
    if (next.level == cmd.value) return nullptr;
    if (next.level != '?' && (next.rule != 'X' || relay.mode != 'O')) return F("LEVEL");
    next.level = cmd.value;
    if (!save(cmd.channel, next)) return F("EEPROM");
    relay.config = next;
    setupOutput(cmd.channel);
    return nullptr;
  }
  if (cmd.action == 'O') {
    relay.mode = 'O';
  } else if (cmd.action == 'M') {
    if (relay.config.level == '?') return F("LEVEL");
    relay.mode = 'M';
    relay.until = now + 1000UL * cmd.a;
  } else if (cmd.action == 'A') {
    relay.mode = 'A';
  } else {
    next = {cmd.a, cmd.b, cmd.value, next.level};
    if (!save(cmd.channel, next)) return F("EEPROM");
    if (next.rule != relay.config.rule || next.on != relay.config.on || next.off != relay.config.off) {
      relay.automaticOn = false;
    }
    relay.config = next;
    relay.mode = 'A';
  }
  return nullptr;
}

void Relays::reply(Stream& port) {
  if (request.id == 0) return;
  const auto* error = apply(request, millis());
  update(millis());
  // Keep DATA, READY and ACK unchanged for existing telemetry clients.
  char response[39];
  const Channel& relay = channels[request.channel];
  if (error) {
    port.print(F("RELAYERR:"));
    port.print(static_cast<unsigned>(request.id));
    port.print(':');
    port.println(error);
  } else {
    snprintf_P(response, sizeof(response), PSTR("RELAY:%u:%u:%u:%c:%c:%u:%u:%c"),
               static_cast<unsigned>(request.id), static_cast<unsigned>(request.channel + 1),
               static_cast<unsigned>(relay.output), relay.mode, relay.config.rule,
               static_cast<unsigned>(relay.config.on), static_cast<unsigned>(relay.config.off),
               relay.config.level);
    port.println(response);
  }
  request.id = 0;
}
