#pragma once

#include <SD.h>

// Each line is marked delivered only after the receiver commits it.
class Outbox {
 public:
  static constexpr uint8_t lineSize = 96;
  explicit Outbox(uint8_t chipSelect) : chipSelect(chipSelect) {}

  bool mount(uint32_t now);
  bool append(const char* record, uint32_t now);
  bool next(char* record, uint32_t now);
  bool acknowledge();

 private:
  struct Journal {
    explicit Journal(const char* name) : name(name) {}
    const char* name;
    uint32_t position = 0;
    bool scan = true;
  };

  uint8_t chipSelect;
  Sd2Card card;
  SdVolume volume;
  SdFile root;
  Journal legacy{"LOG.TXT"};
  Journal pending{"OUTBOX.LOG"};
  Journal* offered = nullptr;
  uint32_t offeredEnd = 0;
  uint32_t retryAfter = 0;
  bool mounted = false;
  bool retryScheduled = false;

  void fail();
  bool readNext(Journal& journal, char* record);
  void removeDrained(Journal& journal, SdFile& file);
};
