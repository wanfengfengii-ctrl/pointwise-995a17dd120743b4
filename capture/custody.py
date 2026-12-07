from dataclasses import dataclass

from capture.catalog import find_frame, find_slot_frame
from capture.frame import FrameRef, verify_frame_bytes


@dataclass(frozen=True)
class Preparation:
    attempt: int
    frame: FrameRef
    status: str


def initialize_custody(db):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS custody (
            attempt INTEGER PRIMARY KEY,
            frame_id TEXT NOT NULL REFERENCES frames(frame_id),
            slot INTEGER NOT NULL CHECK(slot IN (0, 1)),
            status TEXT NOT NULL CHECK(status IN ('prepared', 'missing', 'released'))
        )''')
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_station_hold ON custody((1)) WHERE status = 'prepared'")


def get_preparation(db, attempt):
    row = db.execute('SELECT frame_id, status FROM custody WHERE attempt = ?', (attempt,)).fetchone()
    if row is None:
        return None
    return Preparation(attempt, find_frame(db, row['frame_id']).frame, row['status'])


def protected_slots(db):
    return {row['slot'] for row in db.execute("SELECT slot FROM custody WHERE status = 'prepared'")}


def prepare_frame(db, attempt, frame):
    with db:
        db.execute('BEGIN IMMEDIATE')
        previous = get_preparation(db, attempt)
        if previous is not None:
            return previous if previous.frame == frame else None
        original = find_frame(db, frame.frame_id)
        if original is None or original.frame != frame:
            return None
        live = find_slot_frame(db, frame.slot)
        status = 'missing'
        if not original.evicted and live is not None and live.frame == frame:
            if protected_slots(db):
                return None
            pixels = db.execute('SELECT pixels FROM slots WHERE slot = ?', (frame.slot,)).fetchone()[0]
            try:
                verify_frame_bytes(frame, pixels)
            except ValueError:
                pass
            else:
                status = 'prepared'
        db.execute('INSERT INTO custody VALUES (?, ?, ?, ?)', (attempt, frame.frame_id, frame.slot, status))
    return Preparation(attempt, frame, status)


def release_frame(db, attempt, frame):
    with db:
        db.execute('BEGIN IMMEDIATE')
        original = find_frame(db, frame.frame_id)
        if original is None or original.frame != frame:
            return False
        previous = get_preparation(db, attempt)
        if previous is None:
            # Fence a prepare that was sent before this attempt ended.
            db.execute('INSERT INTO custody VALUES (?, ?, ?, ?)', (attempt, frame.frame_id, frame.slot, 'released'))
        elif previous.frame != frame:
            return False
        elif previous.status != 'released':
            db.execute("UPDATE custody SET status = 'released' WHERE attempt = ?", (attempt,))
    return True
