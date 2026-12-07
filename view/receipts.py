import json
from dataclasses import asdict, dataclass

from capture.frame import FrameRef


@dataclass(frozen=True)
class ComparisonRequest:
    attempt: int
    lesson: str
    trigger: str
    request_id: str
    frames: tuple[FrameRef, ...]


@dataclass(frozen=True)
class ComparisonReceipt:
    request: ComparisonRequest
    status: str
    comparison_id: str | None
    settled: bool

    def public(self):
        request = self.request
        result = {'lesson': request.lesson, 'trigger': request.trigger, 'request_id': request.request_id,
                  'status': self.status}
        if self.comparison_id is not None:
            result['comparison_id'] = self.comparison_id
            result['frames'] = [frame.public() for frame in request.frames]
        return result


def initialize_comparisons(db):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS comparisons (
            attempt INTEGER PRIMARY KEY AUTOINCREMENT,
            lesson TEXT NOT NULL,
            trigger TEXT NOT NULL,
            request_id TEXT NOT NULL,
            frames TEXT,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'open', 'missing', 'ended')),
            comparison_id TEXT UNIQUE,
            settled INTEGER NOT NULL DEFAULT 0 CHECK(settled IN (0, 1)),
            UNIQUE(lesson, request_id),
            FOREIGN KEY(lesson, trigger) REFERENCES shot_requests(lesson, trigger),
            CHECK(status <> 'open' OR (comparison_id IS NOT NULL AND frames IS NOT NULL))
        )''')
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_open_per_lesson ON comparisons(lesson) WHERE status = 'open'")
        db.execute('''CREATE UNIQUE INDEX IF NOT EXISTS one_preparation_per_lesson ON comparisons(lesson)
            WHERE status = 'pending' AND frames IS NOT NULL''')


def _receipt(row):
    if row is None:
        return None
    frames = () if row['frames'] is None else tuple(FrameRef(**value) for value in json.loads(row['frames']))
    request = ComparisonRequest(row['attempt'], row['lesson'], row['trigger'], row['request_id'], frames)
    return ComparisonReceipt(request, row['status'], row['comparison_id'], bool(row['settled']))


def bind_request(db, lesson, trigger, request_id):
    db.execute('INSERT INTO comparisons(lesson, trigger, request_id) VALUES (?, ?, ?)', (lesson, trigger, request_id))
    return find_request(db, lesson, request_id)


def find_request(db, lesson, request_id):
    return _receipt(db.execute('SELECT * FROM comparisons WHERE lesson = ? AND request_id = ?', (lesson, request_id)).fetchone())


def find_comparison(db, comparison_id):
    return _receipt(db.execute('SELECT * FROM comparisons WHERE comparison_id = ?', (comparison_id,)).fetchone())


def find_attempt(db, attempt):
    return _receipt(db.execute('SELECT * FROM comparisons WHERE attempt = ?', (attempt,)).fetchone())


def find_open_comparison(db, lesson):
    return _receipt(db.execute("SELECT * FROM comparisons WHERE lesson = ? AND status = 'open'", (lesson,)).fetchone())


def find_preparing(db, lesson):
    return _receipt(db.execute("SELECT * FROM comparisons WHERE lesson = ? AND status = 'pending' AND frames IS NOT NULL",
                               (lesson,)).fetchone())


def list_lesson_comparisons(db, lesson):
    return [_receipt(row) for row in db.execute('SELECT * FROM comparisons WHERE lesson = ? ORDER BY attempt', (lesson,))]


def attach_frames(db, receipt, frames):
    request = receipt.request
    if (len(frames) != 2 or tuple(frame.mount for frame in frames) != ('甲', '乙')
            or frames[0].station == frames[1].station
            or any((frame.lesson, frame.trigger) != (request.lesson, request.trigger) for frame in frames)):
        raise ValueError('办理出处须为同课同次的双镜原片')
    changed = db.execute("UPDATE comparisons SET frames = ? WHERE attempt = ? AND status = 'pending' AND frames IS NULL",
                         (json.dumps([asdict(frame) for frame in frames]), request.attempt))
    if changed.rowcount != 1:
        raise RuntimeError('办理已绑定原片或已收口')
    return find_attempt(db, request.attempt)


def save_resolution(db, receipt, status):
    allowed = {'pending': {'open', 'missing', 'ended'}, 'open': {'ended'}}
    if status not in allowed.get(receipt.status, ()):
        raise ValueError('无效的对照状态转换')
    attempt = receipt.request.attempt
    comparison_id = f'pair-{attempt}' if status == 'open' else receipt.comparison_id
    changed = db.execute('UPDATE comparisons SET status = ?, comparison_id = ? WHERE attempt = ? AND status = ?',
                         (status, comparison_id, attempt, receipt.status))
    if changed.rowcount != 1:
        raise RuntimeError('对照状态已变化')
    return find_attempt(db, attempt)


def mark_settled(db, attempt):
    db.execute("UPDATE comparisons SET settled = 1 WHERE attempt = ? AND status IN ('missing', 'ended')", (attempt,))
