from dataclasses import dataclass

from lesson.mounts import MOUNT_ORDER
from trigger.receipts import ShotReceipt, list_receipts
from trigger.requests import ShotRequest, find_shot, list_lesson_shots


@dataclass(frozen=True)
class ShotStatus:
    shot: ShotRequest
    receipts: tuple[ShotReceipt, ...]

    @property
    def status(self):
        return ('waiting', 'partial', 'ready')[len(self.receipts)]

    @property
    def missing_mounts(self):
        present = {receipt.frame.mount for receipt in self.receipts}
        return [mount for mount in MOUNT_ORDER if mount not in present]

    def public(self):
        return {
            'status': self.status,
            'lesson': self.shot.lesson,
            'trigger': self.shot.trigger,
            'round': self.shot.number,
            'frames': [receipt.frame.public() for receipt in self.receipts],
            'missing_mounts': self.missing_mounts,
        }


def get_shot_status(db, lesson, trigger):
    shot = find_shot(db, lesson, trigger)
    if shot is None:
        return None
    return ShotStatus(shot, list_receipts(db, lesson, trigger))


def list_lesson_shot_statuses(db, lesson):
    return [ShotStatus(shot, list_receipts(db, lesson, shot.trigger)) for shot in list_lesson_shots(db, lesson)]
