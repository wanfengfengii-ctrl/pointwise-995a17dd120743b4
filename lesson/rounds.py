from dataclasses import dataclass


@dataclass(frozen=True)
class ObservationRound:
    lesson: str
    trigger: str
    number: int


def initialize_rounds(db):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS rounds (
            lesson TEXT NOT NULL REFERENCES lessons(lesson),
            trigger TEXT NOT NULL,
            number INTEGER NOT NULL CHECK(number > 0),
            PRIMARY KEY(lesson, trigger),
            UNIQUE(lesson, number)
        )''')


def find_round(db, lesson, trigger):
    row = db.execute('SELECT lesson, trigger, number FROM rounds WHERE lesson = ? AND trigger = ?', (lesson, trigger)).fetchone()
    return ObservationRound(*row) if row is not None else None


def assign_round(db, lesson, trigger):
    existing = find_round(db, lesson, trigger)
    if existing is not None:
        return existing
    number = db.execute('SELECT COALESCE(MAX(number), 0) + 1 FROM rounds WHERE lesson = ?', (lesson,)).fetchone()[0]
    db.execute('INSERT INTO rounds VALUES (?, ?, ?)', (lesson, trigger, number))
    return ObservationRound(lesson, trigger, number)


def list_rounds(db, lesson):
    rows = db.execute('SELECT lesson, trigger, number FROM rounds WHERE lesson = ? ORDER BY number', (lesson,))
    return [ObservationRound(*row) for row in rows]
