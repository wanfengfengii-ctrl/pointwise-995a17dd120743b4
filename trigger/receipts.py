import json
from dataclasses import asdict, dataclass

from capture.frame import FrameRef, frame_digest
from lesson.mounts import MOUNT_ORDER


@dataclass(frozen=True)
class ShotReceipt:
    frame: FrameRef
    counts: tuple[int, ...]


def initialize_shot_receipts(db):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS shot_receipts (
            lesson TEXT NOT NULL,
            trigger TEXT NOT NULL,
            mount TEXT NOT NULL CHECK(mount IN ('甲', '乙')),
            frame_id TEXT NOT NULL UNIQUE,
            frame TEXT NOT NULL,
            counts TEXT NOT NULL,
            PRIMARY KEY(lesson, trigger, mount),
            FOREIGN KEY(lesson, trigger) REFERENCES shot_requests(lesson, trigger)
        )''')


def _read_receipt(row):
    return ShotReceipt(FrameRef(**json.loads(row['frame'])), tuple(json.loads(row['counts'])))


def accept_receipt(db, shot, mount, station, report):
    frame = report.frame
    sample = shot.samples[mount]
    if (frame.lesson, frame.trigger, frame.mount, frame.station) != (shot.lesson, shot.trigger, mount, station):
        return None
    if (frame.width, frame.height, frame.digest) != (sample.width, sample.height, frame_digest(sample.pixels)):
        return None
    accepted = ShotReceipt(frame, report.counts)
    with db:
        row = db.execute('SELECT frame, counts FROM shot_receipts WHERE lesson = ? AND trigger = ? AND mount = ?',
                         (shot.lesson, shot.trigger, mount)).fetchone()
        if row is not None:
            previous = _read_receipt(row)
            return previous if previous == accepted else None
        db.execute('INSERT INTO shot_receipts VALUES (?, ?, ?, ?, ?, ?)', (
            shot.lesson, shot.trigger, mount, frame.frame_id, json.dumps(asdict(frame)), json.dumps(report.counts),
        ))
    return accepted


def list_receipts(db, lesson, trigger):
    rows = db.execute('SELECT mount, frame, counts FROM shot_receipts WHERE lesson = ? AND trigger = ?', (lesson, trigger))
    by_mount = {row['mount']: _read_receipt(row) for row in rows}
    return tuple(by_mount[mount] for mount in MOUNT_ORDER if mount in by_mount)
