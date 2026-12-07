import re
from dataclasses import dataclass

from lesson.mounts import MountBinding, check_mount_conflict, validate_mounts


class BusinessError(Exception):
    def __init__(self, http_status, status, detail):
        super().__init__(detail)
        self.http_status = http_status
        self.status = status


def identifier(value):
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', value) is None:
        raise BusinessError(400, 'invalid_input', '标识符格式无效')
    return value


@dataclass(frozen=True)
class Lesson:
    lesson: str
    mounts: MountBinding
    status: str

    def public(self):
        return {'lesson': self.lesson, 'mounts': self.mounts.as_dict(), 'status': self.status}


def initialize_lessons(db):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS lessons (
            lesson TEXT PRIMARY KEY,
            first_station TEXT NOT NULL,
            second_station TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('active', 'handed_over')),
            CHECK(first_station <> second_station)
        )''')


def get_lesson(db, lesson):
    row = db.execute('SELECT * FROM lessons WHERE lesson = ?', (lesson,)).fetchone()
    if row is None:
        return None
    return Lesson(row['lesson'], MountBinding(row['first_station'], row['second_station']), row['status'])


def start_lesson(db, lesson, mounts, stations):
    lesson = identifier(lesson)
    try:
        binding = validate_mounts(mounts, stations)
    except ValueError as exc:
        raise BusinessError(400, 'invalid_mounts', str(exc)) from exc

    with db:
        db.execute('BEGIN IMMEDIATE')
        old = get_lesson(db, lesson)
        if old is not None:
            if old.status == 'active' and old.mounts == binding:
                return old
            raise BusinessError(409, 'lesson_conflict', '课程号已有其他绑定或已经交班')
        active = db.execute("SELECT first_station, second_station FROM lessons WHERE status = 'active'")
        if check_mount_conflict(binding, (MountBinding(*row) for row in active)):
            raise BusinessError(409, 'mount_conflict', '实镜站正由活动课使用')
        db.execute('INSERT INTO lessons VALUES (?, ?, ?, ?)', (lesson, binding.first, binding.second, 'active'))
    return Lesson(lesson, binding, 'active')


def mark_handed_over(db, lesson):
    result = db.execute("UPDATE lessons SET status = 'handed_over' WHERE lesson = ? AND status = 'active'", (lesson,))
    if result.rowcount != 1:
        raise RuntimeError('交班提交缺少活动课程')
