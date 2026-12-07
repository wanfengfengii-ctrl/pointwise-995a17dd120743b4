from dataclasses import dataclass

from proof.history import get_confirmed_proof
from proof.quality import GrayProof
from trigger.status import ShotStatus, get_shot_status


@dataclass(frozen=True)
class PairProof:
    shot: ShotStatus
    proofs: tuple[GrayProof, ...]

    def public(self):
        result = self.shot.public()
        result['frames'] = [receipt.frame.public() | proof.public()
                            for receipt, proof in zip(self.shot.receipts, self.proofs, strict=True)]
        return result


def get_pair_proof(db, lesson, trigger):
    status = get_shot_status(db, lesson, trigger)
    if status is None:
        return None
    proofs = tuple(get_confirmed_proof(db, receipt) for receipt in status.receipts)
    return PairProof(status, proofs)
