from capture.catalog import StationReceipt, find_slot_frame, find_station_receipt, mark_evicted, record_frame
from capture.custody import protected_slots
from capture.frame import FrameRef, frame_digest, validate_gray_frame
from proof.quality import compute_gray_proof

SLOTS_PER_STATION = 2


def choose_capture_slot(db):
    protected = protected_slots(db)
    rows = db.execute('SELECT slot FROM slots ORDER BY sequence IS NOT NULL, sequence, slot')
    return next((row['slot'] for row in rows if row['slot'] not in protected), None)


def capture_frame(db, lesson, trigger, mount, width, height, pixels):
    validate_gray_frame(width, height, pixels)
    digest = frame_digest(pixels)
    with db:
        db.execute('BEGIN IMMEDIATE')
        previous = find_station_receipt(db, lesson, trigger, mount)
        if previous is not None:
            frame = previous.frame
            if (frame.width, frame.height, frame.digest) != (width, height, digest):
                raise ValueError('本站已提交同号异参实拍')
            return previous

        slot = choose_capture_slot(db)
        if slot is None:
            return None
        station = db.execute('SELECT station_id FROM station_config').fetchone()[0]
        sequence = db.execute('SELECT COALESCE(MAX(sequence), 0) + 1 FROM frames').fetchone()[0]
        frame = FrameRef(f'{station}-{sequence}', lesson, trigger, mount, station, slot, width, height, digest)
        proof = compute_gray_proof(width, height, pixels)
        previous_in_slot = find_slot_frame(db, slot)
        if previous_in_slot is not None:
            mark_evicted(db, previous_in_slot.frame.frame_id)
        receipt = StationReceipt(frame, proof.counts)
        record_frame(db, sequence, receipt, pixels)
    return receipt
