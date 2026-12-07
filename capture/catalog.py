import json
from dataclasses import dataclass

from capture.frame import FrameRef


@dataclass(frozen=True)
class StationReceipt:
    frame: FrameRef
    counts: tuple[int, ...]
    evicted: bool = False


def initialize_station(db, station, display_name, slots):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS station_config (
            station_id TEXT PRIMARY KEY, display_name TEXT NOT NULL
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS frames (
            sequence INTEGER PRIMARY KEY,
            frame_id TEXT NOT NULL UNIQUE,
            lesson TEXT NOT NULL,
            trigger TEXT NOT NULL,
            mount TEXT NOT NULL,
            station TEXT NOT NULL,
            slot INTEGER NOT NULL CHECK(slot IN (0, 1)),
            width INTEGER NOT NULL CHECK(width > 0),
            height INTEGER NOT NULL CHECK(height > 0),
            digest TEXT NOT NULL,
            counts TEXT NOT NULL,
            evicted INTEGER NOT NULL DEFAULT 0 CHECK(evicted IN (0, 1)),
            UNIQUE(lesson, trigger, mount)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS slots (
            slot INTEGER PRIMARY KEY CHECK(slot IN (0, 1)),
            sequence INTEGER UNIQUE REFERENCES frames(sequence),
            pixels BLOB,
            CHECK((sequence IS NULL) = (pixels IS NULL))
        )''')
        db.execute('INSERT OR IGNORE INTO station_config VALUES (?, ?)', (station, display_name))
        db.executemany('INSERT OR IGNORE INTO slots(slot) VALUES (?)', ((slot,) for slot in range(slots)))


def _receipt(row):
    if row is None:
        return None
    frame = FrameRef(row['frame_id'], row['lesson'], row['trigger'], row['mount'], row['station'],
                     row['slot'], row['width'], row['height'], row['digest'])
    return StationReceipt(frame, tuple(json.loads(row['counts'])), bool(row['evicted']))


def record_frame(db, sequence, receipt, pixels):
    frame = receipt.frame
    db.execute('''INSERT INTO frames(sequence, frame_id, lesson, trigger, mount, station, slot,
        width, height, digest, counts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''', (
        sequence, frame.frame_id, frame.lesson, frame.trigger, frame.mount, frame.station,
        frame.slot, frame.width, frame.height, frame.digest, json.dumps(receipt.counts),
    ))
    changed = db.execute('UPDATE slots SET sequence = ?, pixels = ? WHERE slot = ?', (sequence, pixels, frame.slot))
    if changed.rowcount != 1:
        raise RuntimeError('实拍缺少已初始化的槽')


def find_frame(db, frame_id):
    return _receipt(db.execute('SELECT * FROM frames WHERE frame_id = ?', (frame_id,)).fetchone())


def find_slot_frame(db, slot):
    return _receipt(db.execute('''SELECT f.* FROM slots AS s JOIN frames AS f USING(sequence)
        WHERE s.slot = ?''', (slot,)).fetchone())


def find_station_receipt(db, lesson, trigger, mount):
    return _receipt(db.execute('SELECT * FROM frames WHERE lesson = ? AND trigger = ? AND mount = ?',
                               (lesson, trigger, mount)).fetchone())


def mark_evicted(db, frame_id):
    db.execute('UPDATE frames SET evicted = 1 WHERE frame_id = ?', (frame_id,))
