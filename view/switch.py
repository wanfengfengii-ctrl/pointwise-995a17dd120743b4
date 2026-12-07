import json
from dataclasses import asdict, dataclass

from capture.catalog import find_slot_frame, find_station_receipt
from capture.frame import FrameRef, verify_frame_bytes
from lesson.mounts import MOUNT_ORDER
from lesson.session import BusinessError, get_lesson, identifier
from trigger.receipts import list_receipts
from view.receipts import (attach_frames, bind_request, find_attempt, find_comparison, find_request,
                           save_resolution)
from view.recovery import reconcile_release


@dataclass(frozen=True)
class SwitchRequest:
    lesson: str
    request_id: str
    trigger: str
    old_attempt: int
    old_comparison_id: str
    status: str
    new_attempt: int | None


@dataclass(frozen=True)
class SwitchHolding:
    frame: FrameRef
    pixels: bytes


def initialize_switches(db):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS switches (
            lesson TEXT PRIMARY KEY,
            request_id TEXT NOT NULL,
            trigger TEXT NOT NULL,
            old_attempt INTEGER NOT NULL,
            old_comparison_id TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('preparing', 'armed', 'open', 'terminated')),
            new_attempt INTEGER
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS switch_frames (
            lesson TEXT NOT NULL,
            trigger TEXT NOT NULL,
            mount TEXT NOT NULL CHECK(mount IN ('甲', '乙')),
            frame TEXT NOT NULL,
            pixels BLOB NOT NULL,
            PRIMARY KEY(lesson, trigger, mount)
        )''')


def _switch(row):
    if row is None:
        return None
    return SwitchRequest(row['lesson'], row['request_id'], row['trigger'], row['old_attempt'],
                         row['old_comparison_id'], row['status'], row['new_attempt'])


def find_switch(db, lesson):
    return _switch(db.execute('SELECT * FROM switches WHERE lesson = ?', (lesson,)).fetchone())


def find_active_switch(db, lesson):
    return _switch(db.execute("SELECT * FROM switches WHERE lesson = ? AND status IN ('preparing', 'armed')",
                              (lesson,)).fetchone())


def is_switch_result(db, attempt):
    row = db.execute("SELECT 1 FROM switches WHERE new_attempt = ? AND status = 'open'", (attempt,)).fetchone()
    return row is not None


def terminate_active_switch(db, old_attempt):
    db.execute("UPDATE switches SET status = 'terminated' WHERE old_attempt = ? AND status IN ('preparing', 'armed')",
               (old_attempt,))


def _find_holding(db, lesson, trigger, mount):
    row = db.execute('SELECT frame, pixels FROM switch_frames WHERE lesson = ? AND trigger = ? AND mount = ?',
                     (lesson, trigger, mount)).fetchone()
    if row is None:
        return None
    return SwitchHolding(FrameRef(**json.loads(row['frame'])), row['pixels'])


def _probe_target(db, stations, exchange, lesson, trigger):
    # A confirmed receipt proves the target already has an actual first capture.
    if list_receipts(db, lesson.lesson, trigger):
        return 'captured'
    unclear = False
    for mount, station in lesson.mounts.items():
        reply = exchange.call('shot_status', station, lambda: (
            True, find_station_receipt(stations[station], lesson.lesson, trigger, mount)))
        if reply is None:
            unclear = True
        elif reply[1] is not None:
            return 'captured'
    return 'unclear' if unclear else 'clear'


def secure_switch_frames(db, stations, lesson, switch):
    # Direct station queries are used so the first capture is preserved even if
    # its submission reply was lost; runs before any capture can reuse the slot.
    for mount, station in lesson.mounts.items():
        if _find_holding(db, lesson.lesson, switch.trigger, mount) is not None:
            continue
        source = stations[station]
        receipt = find_station_receipt(source, lesson.lesson, switch.trigger, mount)
        if receipt is None or receipt.evicted:
            continue
        frame = receipt.frame
        live = find_slot_frame(source, frame.slot)
        if live is None or live.frame != frame:
            continue
        pixels = source.execute('SELECT pixels FROM slots WHERE slot = ?', (frame.slot,)).fetchone()['pixels']
        try:
            verify_frame_bytes(frame, pixels)
        except ValueError:
            continue
        with db:
            db.execute('INSERT OR IGNORE INTO switch_frames VALUES (?, ?, ?, ?, ?)',
                       (lesson.lesson, switch.trigger, mount, json.dumps(asdict(frame)), pixels))


def _verified_frames(db, lesson, trigger):
    frames = []
    for mount in MOUNT_ORDER:
        holding = _find_holding(db, lesson, trigger, mount)
        if holding is None:
            return None
        try:
            verify_frame_bytes(holding.frame, holding.pixels)
        except ValueError:
            return None
        frames.append(holding.frame)
    return tuple(frames)


def switch_images(db, request):
    # The desk-held originals of a completed switch; None if any cannot be verified.
    images = []
    for frame in request.frames:
        holding = _find_holding(db, request.lesson, request.trigger, frame.mount)
        if holding is None or holding.frame != frame:
            return None
        try:
            verify_frame_bytes(frame, holding.pixels)
        except ValueError:
            return None
        images.append(holding.pixels)
    return tuple(images)


def _progress(switch, status):
    return {'lesson': switch.lesson, 'trigger': switch.trigger, 'request_id': switch.request_id,
            'status': status}


def request_switch(db, stations, exchange, comparison_id, request_id, trigger):
    request_id, trigger = identifier(request_id), identifier(trigger)
    receipt = find_comparison(db, comparison_id)
    if receipt is None:
        raise BusinessError(404, 'unknown_comparison', '未知对照号')
    lesson_key = receipt.request.lesson
    switch = find_switch(db, lesson_key)
    if switch is not None:
        if switch.old_comparison_id != comparison_id:
            raise BusinessError(409, 'request_conflict', '本课换看已凭其他对照号登记')
        if switch.request_id != request_id or switch.trigger != trigger:
            raise BusinessError(409, 'request_conflict', '换看请求号或目标触发与登记不符')
        if switch.status == 'terminated':
            raise BusinessError(409, 'request_conflict', '换看已终止，不能续办')
        if switch.status == 'open':
            return find_attempt(db, switch.new_attempt).public()
        return advance_switch(db, stations, exchange, get_lesson(db, lesson_key), switch)
    if receipt.status != 'open':
        raise BusinessError(409, 'open_conflict', '旧对照不在开放状态，不能首办换看')
    if find_request(db, lesson_key, request_id) is not None:
        raise BusinessError(409, 'request_conflict', '请求号已用于本课其他对照办理')
    lesson = get_lesson(db, lesson_key)
    probe = _probe_target(db, stations, exchange, lesson, trigger)
    if probe == 'captured':
        raise BusinessError(400, 'invalid_input', '首办目标已有实际首拍')
    switch = SwitchRequest(lesson_key, request_id, trigger, receipt.request.attempt, comparison_id,
                           'armed' if probe == 'clear' else 'preparing', None)
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('INSERT INTO switches(lesson, request_id, trigger, old_attempt, old_comparison_id, status) '
                   'VALUES (?, ?, ?, ?, ?, ?)', (switch.lesson, switch.request_id, switch.trigger,
                                                 switch.old_attempt, switch.old_comparison_id, switch.status))
    return _progress(switch, 'armed' if switch.status == 'armed' else 'pending')


def advance_switch(db, stations, exchange, lesson, switch):
    if switch.status == 'preparing':
        probe = _probe_target(db, stations, exchange, lesson, switch.trigger)
        if probe == 'captured':
            with db:
                db.execute("DELETE FROM switches WHERE lesson = ? AND status = 'preparing'", (lesson.lesson,))
            raise BusinessError(400, 'invalid_input', '首办目标已有实际首拍')
        if probe == 'unclear':
            return _progress(switch, 'pending')
        with db:
            db.execute("UPDATE switches SET status = 'armed' WHERE lesson = ? AND status = 'preparing'",
                       (lesson.lesson,))
        return _progress(switch, 'armed')
    secure_switch_frames(db, stations, lesson, switch)
    frames = _verified_frames(db, lesson.lesson, switch.trigger)
    if frames is None:
        return _progress(switch, 'pending')
    old_receipt = find_attempt(db, switch.old_attempt)
    if old_receipt is None or old_receipt.status != 'open':
        with db:
            terminate_active_switch(db, switch.old_attempt)
        raise BusinessError(409, 'request_conflict', '旧对照已不在开放状态，换看终止')
    with db:
        db.execute('BEGIN IMMEDIATE')
        ended = save_resolution(db, old_receipt, 'ended')
        receipt = bind_request(db, lesson.lesson, switch.trigger, switch.request_id)
        receipt = attach_frames(db, receipt, frames)
        receipt = save_resolution(db, receipt, 'open')
        changed = db.execute("UPDATE switches SET status = 'open', new_attempt = ? "
                             "WHERE lesson = ? AND status = 'armed'", (receipt.request.attempt, lesson.lesson))
        if changed.rowcount != 1:
            raise RuntimeError('换看状态已变化')
    reconcile_release(db, stations, exchange, ended)
    return receipt.public()
