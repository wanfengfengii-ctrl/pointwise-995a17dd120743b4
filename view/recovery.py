from capture.custody import get_preparation, prepare_frame, release_frame
from view.receipts import find_attempt, mark_settled


def _query_preparation(stations, exchange, attempt, frame):
    station = frame.station
    return exchange.call('preparation_status', station, lambda: get_preparation(stations[station], attempt))


def reconcile_preparation(db, stations, exchange, request, frame):
    previous = _query_preparation(stations, exchange, request.attempt, frame)
    if previous is not None:
        return previous if previous.attempt == request.attempt and previous.frame == frame else None
    station = frame.station
    reply = exchange.call('prepare', station, lambda: prepare_frame(stations[station], request.attempt, frame))
    if reply is None or reply.attempt != request.attempt or reply.frame != frame:
        return None
    return accept_preparation_reply(db, stations, exchange, reply)


def accept_preparation_reply(db, stations, exchange, reply):
    current = find_attempt(db, reply.attempt)
    if current is None or reply.frame not in current.request.frames:
        return None
    if current.status in ('ended', 'missing'):
        reconcile_release(db, stations, exchange, current)
        return None
    durable = _query_preparation(stations, exchange, reply.attempt, reply.frame)
    return durable if durable == reply else None


def reconcile_release(db, stations, exchange, receipt):
    if receipt.status not in ('ended', 'missing'):
        return False
    if receipt.settled:
        return True
    request = receipt.request
    released = []
    for frame in request.frames:
        released.append(exchange.call('release', frame.station, lambda: release_frame(
            stations[frame.station], request.attempt, frame,
        )))
    if all(released):
        with db:
            mark_settled(db, request.attempt)
        return True
    return False
