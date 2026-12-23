#include "Outbox.h"
#include <avr/pgmspace.h>

namespace {
constexpr char delivered = '!';
constexpr char pendingMarker = '+';

// Remove an incomplete final append without touching complete records.
bool repairTail(SdFile& file) {
  uint32_t end = file.fileSize();
  const uint32_t original = end;
  while (end > 0 && original - end < Outbox::lineSize + 2) {
    if (!file.seekSet(end - 1)) return false;
    const int value = file.read();
    if (value < 0) return false;
    if (value == '\n') break;
    --end;
  }
  if (end == original) return true;
  if (original - end >= Outbox::lineSize + 2) return false;
  Serial.println(F("SD PARTIAL TAIL"));
  return file.truncate(end);
}
}  // namespace

bool Outbox::mount(uint32_t now) {
  if (mounted) return true;
  if (retryScheduled && static_cast<int32_t>(now - retryAfter) < 0) return false;
  retryAfter = now + 5000;
  retryScheduled = true;

  if (root.isOpen()) root.close();
  if (!card.init(SPI_HALF_SPEED, chipSelect) || !volume.init(&card) ||
      !root.openRoot(&volume)) {
    Serial.println(F("SD INIT ERR"));
    return false;
  }
  legacy.position = pending.position = 0;
  legacy.scan = pending.scan = true;
  mounted = true;
  Serial.println(F("SD READY"));
  return true;
}

void Outbox::fail() {
  mounted = false;
  offered = nullptr;
  retryAfter = millis() + 5000;
  retryScheduled = true;
  Serial.println(F("SD IO ERR"));
}

bool Outbox::append(const char* record, uint32_t now) {
  if (!mount(now)) return false;
  SdFile file;
  if (!file.open(&root, pending.name, O_READ | O_WRITE | O_CREAT | O_APPEND)) {
    fail();
    return false;
  }
  const size_t length = strlen(record);
  const bool written = repairTail(file) && file.write(static_cast<uint8_t>(pendingMarker)) == 1 &&
                       file.write(record, length) == length &&
                       file.write(static_cast<uint8_t>('\n')) == 1;
  const bool closed = file.close();  // SdFile::close checks the result of sync().
  if (!written || !closed) {
    fail();
    return false;
  }
  pending.scan = true;
  return true;
}

void Outbox::removeDrained(Journal& journal, SdFile& file) {
  if (!file.close() || !SdFile::remove(&root, journal.name)) {
    fail();
    return;
  }
  journal.position = 0;
  journal.scan = false;
}

bool Outbox::snapshot(Journal& journal) {
  journal.position = 0;
  SdFile file;
  journal.scan = file.open(&root, journal.name, O_READ);
  journal.snapshotEnd = journal.scan ? file.fileSize() : 0;
  if (!journal.scan || file.close()) return true;
  fail();
  return false;
}

bool Outbox::beginReplay(uint32_t now) {
  return mount(now) && snapshot(replayLegacy) && snapshot(replayPending);
}

Outbox::Replay Outbox::nextReplay(char* record) {
  Journal& journal = replayLegacy.scan ? replayLegacy : replayPending;
  if (mounted && readNext(journal, record, true)) return Replay::record;
  if (!mounted) return Replay::error;
  return (replayLegacy.scan || replayPending.scan) ? Replay::pending : Replay::done;
}

bool Outbox::readNext(Journal& journal, char* record, bool replay) {
  if (!journal.scan) return false;
  SdFile file;
  // A missing file is the usual empty-queue state.
  if (!file.open(&root, journal.name, O_READ)) {
    journal.scan = false;
    if (replay) fail();
    return false;
  }

  const uint32_t limit = replay ? journal.snapshotEnd : file.fileSize();
  if (file.fileSize() < limit || !file.seekSet(journal.position)) {
    file.close();
    fail();
    return false;
  }

  // Yield periodically when scanning a long confirmed prefix after a reboot.
  for (uint8_t scanned = 0; scanned < 12; ++scanned) {
    if (file.curPosition() == limit) {
      if (replay) {
        journal.scan = false;
        if (!file.close()) fail();
      } else {
        removeDrained(journal, file);
      }
      return false;
    }
    const uint32_t start = file.curPosition();
    const int marker = file.read();
    if (marker != delivered && marker != (journal.legacyFormat ? 'T' : pendingMarker)) {
      file.close();
      fail();
      return false;
    }

    uint8_t length = 0;
    if (journal.legacyFormat && marker != delivered) {
      length = snprintf_P(record, lineSize, PSTR("legacy-%lu;T"), static_cast<unsigned long>(start));
    }

    int value = 0;
    bool tooLong = false;
    while (file.curPosition() < limit) {
      value = file.read();
      if (value < 0 || value == '\n') break;
      if (marker == delivered || value == '\r') continue;
      if (length == lineSize - 1) {
        tooLong = true;
        break;
      }
      record[length++] = static_cast<char>(value);
    }
    const uint32_t end = file.curPosition();
    if (value != '\n') {
      // A truncated final row can only be an uncompleted SD append.
      if (replay && end == limit && value >= 0 && !tooLong) {
        journal.scan = false;
        if (!file.close()) fail();
        return false;
      }
      if (!replay && end == limit && value >= 0 && !tooLong &&
          file.close() && file.open(&root, journal.name, O_WRITE)) {
        const bool truncated = file.truncate(start);
        if (truncated) {
          Serial.println(F("SD PARTIAL TAIL"));
          removeDrained(journal, file);
          return false;
        }
      }
      file.close();
      fail();
      return false;
    }
    if (marker == delivered) {
      journal.position = end;
      continue;
    }

    record[length] = '\0';
    if (!file.close()) {
      fail();
      return false;
    }
    if (replay) {
      journal.position = end;
    } else {
      offered = &journal;
      offeredEnd = end;
    }
    return true;
  }
  if (!file.close()) fail();
  return false;
}

bool Outbox::next(char* record, uint32_t now) {
  offered = nullptr;
  if (!mount(now)) return false;
  if (readNext(legacy, record)) return true;
  return mounted && readNext(pending, record);
}

bool Outbox::acknowledge() {
  if (offered == nullptr) return false;
  Journal& journal = *offered;
  offered = nullptr;
  SdFile file;
  if (!file.open(&root, journal.name, O_WRITE)) {
    fail();
    return false;
  }
  const bool marked = file.seekSet(journal.position) &&
                      file.write(static_cast<uint8_t>(delivered)) == 1;
  const bool closed = file.close();
  if (!marked || !closed) {
    fail();
    return false;
  }
  journal.position = offeredEnd;
  return true;
}
