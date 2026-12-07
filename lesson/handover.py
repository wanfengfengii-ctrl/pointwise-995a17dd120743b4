import json
from dataclasses import dataclass

from lesson.session import BusinessError, mark_handed_over
from trigger.delivery import reconcile_station_receipts
from trigger.requests import list_lesson_shots
from trigger.status import list_lesson_shot_statuses
from view.close import settle_lesson_custody
from view.receipts import find_open_comparison, list_lesson_comparisons


@dataclass(frozen=True)
class HandoverSummary:
    lesson: str
    observations: list[dict]
    comparisons: list[dict]

    def public(self):
        return {'status': 'handed_over', 'lesson': self.lesson, 'observations': self.observations,
                'comparisons': self.comparisons}


def initialize_handovers(db):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS handovers (
            lesson TEXT PRIMARY KEY REFERENCES lessons(lesson),
            summary TEXT NOT NULL
        )''')


def find_handover(db, lesson):
    row = db.execute('SELECT summary FROM handovers WHERE lesson = ?', (lesson,)).fetchone()
    if row is None:
        return None
    summary = json.loads(row['summary'])
    return HandoverSummary(lesson, summary['observations'], summary['comparisons'])


def submit_handover(db, stations, exchange, lesson):
    key = lesson.lesson
    previous = find_handover(db, key)
    if previous is not None:
        return previous
    if find_open_comparison(db, key) is not None:
        raise BusinessError(409, 'unsettled', '本课仍有开放对照')
    if not settle_lesson_custody(db, stations, exchange, key):
        raise BusinessError(409, 'unsettled', '仍有原片保管待结清')
    for shot in list_lesson_shots(db, key):
        reconcile_station_receipts(db, stations, lesson, shot)
    observations = [status.public() for status in list_lesson_shot_statuses(db, key)]
    comparisons = [receipt.public() for receipt in list_lesson_comparisons(db, key)]
    summary = HandoverSummary(key, observations, comparisons)
    with db:
        db.execute('INSERT INTO handovers VALUES (?, ?)', (key, json.dumps(summary.public())))
        mark_handed_over(db, key)
    return summary
