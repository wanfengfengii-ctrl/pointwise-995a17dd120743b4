from dataclasses import dataclass

from capture.catalog import find_frame
from capture.frame import FrameRef, verify_frame_bytes


class ChunkUnavailable(LookupError):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


@dataclass(frozen=True)
class FrameChunk:
    frame: FrameRef
    offset: int
    pixels: bytes


def read_frame_chunk(db, frame, offset, size, attempt=None):
    if type(offset) is not int or type(size) is not int or offset < 0 or size <= 0 or offset + size > frame.size:
        raise ValueError('分块区间越出该原片')
    row = db.execute('''SELECT substr(s.pixels, ?, ?) AS pixels
        FROM slots AS s JOIN frames AS f USING(sequence)
        WHERE s.slot = ? AND f.frame_id = ? AND f.evicted = 0
        AND f.lesson = ? AND f.trigger = ? AND f.mount = ? AND f.station = ?
        AND f.width = ? AND f.height = ? AND f.digest = ?
        AND (? IS NULL OR EXISTS (
            SELECT 1 FROM custody AS c WHERE c.attempt = ? AND c.frame_id = f.frame_id
            AND c.slot = s.slot AND c.status = 'prepared'
        ))''', (offset + 1, size, frame.slot, frame.frame_id, frame.lesson, frame.trigger,
                frame.mount, frame.station, frame.width, frame.height, frame.digest, attempt, attempt)).fetchone()
    if row is None:
        original = find_frame(db, frame.frame_id)
        if original is not None and original.frame == frame and original.evicted:
            raise ChunkUnavailable('missing')
        raise ChunkUnavailable('pending')
    if not isinstance(row['pixels'], bytes) or len(row['pixels']) != size:
        raise ChunkUnavailable('missing')
    return FrameChunk(frame, offset, row['pixels'])


def join_frame_chunks(frame, chunks):
    pixels = bytearray()
    for chunk in chunks:
        if chunk.frame != frame or chunk.offset != len(pixels) or not chunk.pixels:
            raise ValueError('分块身份或区间不连续')
        pixels.extend(chunk.pixels)
        if len(pixels) > frame.size:
            raise ValueError('分块超出原片尺寸')
    result = bytes(pixels)
    verify_frame_bytes(frame, result)
    return result
