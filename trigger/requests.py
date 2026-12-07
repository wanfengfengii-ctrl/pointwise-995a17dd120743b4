import json
from dataclasses import dataclass

from lesson.mounts import MOUNT_ORDER
from lesson.rounds import assign_round, list_rounds
from lesson.session import BusinessError, identifier
from trigger.samples import SampleInput, parse_sample


@dataclass(frozen=True)
class ShotRequest:
    lesson: str
    trigger: str
    number: int
    samples: dict[str, SampleInput]


def initialize_shot_requests(db):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS shot_requests (
            lesson TEXT NOT NULL,
            trigger TEXT NOT NULL,
            samples TEXT NOT NULL,
            PRIMARY KEY(lesson, trigger),
            FOREIGN KEY(lesson, trigger) REFERENCES rounds(lesson, trigger)
        )''')


def find_shot(db, lesson, trigger):
    row = db.execute('''SELECT s.samples, r.number FROM shot_requests AS s
        JOIN rounds AS r USING(lesson, trigger)
        WHERE s.lesson = ? AND s.trigger = ?''', (lesson, trigger)).fetchone()
    if row is None:
        return None
    samples = {mount: parse_sample(sample) for mount, sample in json.loads(row['samples']).items()}
    return ShotRequest(lesson, trigger, row['number'], samples)


def register_shot(db, lesson, trigger, inputs):
    trigger = identifier(trigger)
    if not isinstance(inputs, dict) or set(inputs) != set(MOUNT_ORDER):
        raise BusinessError(400, 'invalid_frame', '须提供甲乙两镜样例')
    try:
        samples = {mount: parse_sample(inputs[mount]) for mount in MOUNT_ORDER}
    except ValueError as exc:
        raise BusinessError(400, 'invalid_frame', str(exc)) from exc

    with db:
        db.execute('BEGIN IMMEDIATE')
        old = find_shot(db, lesson.lesson, trigger)
        if old is not None:
            if old.samples != samples:
                raise BusinessError(409, 'shot_conflict', '同课同触发的样例已固定')
            return old
        if lesson.status != 'active':
            raise BusinessError(409, 'lesson_closed', '已交班课程不能新触发')
        observation = assign_round(db, lesson.lesson, trigger)
        body = json.dumps({mount: sample.public() for mount, sample in samples.items()})
        db.execute('INSERT INTO shot_requests VALUES (?, ?, ?)', (lesson.lesson, trigger, body))
    return ShotRequest(lesson.lesson, trigger, observation.number, samples)


def list_lesson_shots(db, lesson):
    return [find_shot(db, lesson, observed.trigger) for observed in list_rounds(db, lesson)]
