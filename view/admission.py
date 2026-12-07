from capture.catalog import find_frame
from lesson.session import BusinessError, identifier
from trigger.status import get_shot_status
from view.receipts import (attach_frames, bind_request, find_open_comparison, find_preparing,
                           find_request, list_lesson_comparisons, save_resolution)
from view.recovery import reconcile_preparation, reconcile_release
from view.switch import find_active_switch


def _check_open_conflict(db, lesson):
    if find_open_comparison(db, lesson) is not None:
        raise BusinessError(409, 'open_conflict', '本课已有开放对照')


def request_comparison(db, stations, exchange, lesson, trigger, request_id):
    trigger, request_id = identifier(trigger), identifier(request_id)
    receipt = find_request(db, lesson.lesson, request_id)
    if receipt is not None:
        if receipt.request.trigger != trigger:
            raise BusinessError(409, 'request_conflict', '同课同请求号已绑定其他触发')
        if receipt.status != 'pending':
            return receipt
    if lesson.status != 'active':
        raise BusinessError(409, 'lesson_closed', '已交班课程不能新办对照')
    _check_open_conflict(db, lesson.lesson)
    shot = get_shot_status(db, lesson.lesson, trigger)
    if shot is None:
        raise BusinessError(404, 'unknown_shot', '未登记该触发')
    if receipt is None:
        switch = find_active_switch(db, lesson.lesson)
        if switch is not None and switch.request_id == request_id:
            raise BusinessError(409, 'request_conflict', '请求号已由本课换看登记')
        with db:
            receipt = bind_request(db, lesson.lesson, trigger, request_id)
    return advance_pending_comparison(db, stations, exchange, receipt, shot)


def _confirmed_loss(stations, frame):
    record = find_frame(stations[frame.station], frame.frame_id)
    return record is not None and record.frame == frame and record.evicted


def _finish_missing(db, stations, exchange, receipt):
    with db:
        receipt = save_resolution(db, receipt, 'missing')
    reconcile_release(db, stations, exchange, receipt)
    return receipt


def advance_pending_comparison(db, stations, exchange, receipt, shot):
    if receipt.status != 'pending':
        return receipt
    request = receipt.request
    _check_open_conflict(db, request.lesson)
    if not request.frames:
        frames = tuple(item.frame for item in shot.receipts)
        if any(_confirmed_loss(stations, frame) for frame in frames):
            return _finish_missing(db, stations, exchange, receipt)
        if len(frames) != 2 or find_preparing(db, request.lesson) is not None:
            return receipt
        for old in list_lesson_comparisons(db, request.lesson):
            if old.status in ('ended', 'missing') and not reconcile_release(db, stations, exchange, old):
                return receipt
        with db:
            receipt = attach_frames(db, receipt, frames)
        request = receipt.request

    preparations = [reconcile_preparation(db, stations, exchange, request, frame) for frame in request.frames]
    if any(preparation is not None and preparation.status == 'missing' for preparation in preparations):
        return _finish_missing(db, stations, exchange, receipt)
    if not all(preparation is not None and preparation.status == 'prepared' for preparation in preparations):
        return receipt
    with db:
        _check_open_conflict(db, request.lesson)
        return save_resolution(db, receipt, 'open')
