from capture.catalog import find_station_receipt
from capture.ring import capture_frame
from trigger.receipts import accept_receipt, list_receipts
from trigger.samples import render_sample


class StationExchange:
    """Delivery boundary for independently committed station operations."""

    def call(self, operation, station, action):
        return action()


def dispatch_mount(db, stations, exchange, shot, mount, station):
    source = stations[station]
    original = exchange.call('shot_status', station, lambda: find_station_receipt(source, shot.lesson, shot.trigger, mount))
    if original is None:
        sample = shot.samples[mount]
        original = exchange.call('capture', station, lambda: capture_frame(
            source, shot.lesson, shot.trigger, mount, sample.width, sample.height, render_sample(sample),
        ))
    if original is not None:
        return accept_receipt(db, shot, mount, station, original)
    return None


def dispatch_shot(db, stations, exchange, lesson, shot):
    confirmed = {receipt.frame.mount for receipt in list_receipts(db, shot.lesson, shot.trigger)}
    for mount, station in lesson.mounts.items():
        if mount not in confirmed:
            dispatch_mount(db, stations, exchange, shot, mount, station)


def reconcile_station_receipts(db, stations, lesson, shot):
    # Direct station queries are used for read-side reconciliation and handover.
    for mount, station in lesson.mounts.items():
        original = find_station_receipt(stations[station], shot.lesson, shot.trigger, mount)
        if original is not None:
            accept_receipt(db, shot, mount, station, original)
