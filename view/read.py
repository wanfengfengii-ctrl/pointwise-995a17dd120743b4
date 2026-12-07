from dataclasses import dataclass

from capture.chunks import ChunkUnavailable, join_frame_chunks, read_frame_chunk
from lesson.session import BusinessError
from view.receipts import ComparisonReceipt, find_comparison
from view.switch import is_switch_result, switch_images


@dataclass(frozen=True)
class ComparisonImages:
    receipt: ComparisonReceipt
    images: tuple[bytes, ...] = ()

    def public(self):
        result = self.receipt.public()
        if self.receipt.status == 'open':
            result['images'] = [frame.public() | {'gray': list(pixels)}
                                for frame, pixels in zip(self.receipt.request.frames, self.images, strict=True)]
        return result


def _frame_chunks(station_db, exchange, frame, attempt, chunk_size):
    for offset in range(0, frame.size, chunk_size):
        size = min(chunk_size, frame.size - offset)
        chunk = exchange.call('chunk', frame.station, lambda: read_frame_chunk(station_db, frame, offset, size, attempt))
        if chunk is None:
            raise ChunkUnavailable('pending')
        yield chunk


def read_comparison(db, stations, exchange, comparison_id, chunk_size=4096):
    receipt = find_comparison(db, comparison_id)
    if receipt is None:
        raise BusinessError(404, 'unknown_comparison', '未知对照号')
    if receipt.status == 'ended':
        return ComparisonImages(receipt)
    request = receipt.request
    if is_switch_result(db, request.attempt):
        images = switch_images(db, request)
        if images is None:
            raise BusinessError(503, 'unavailable', '暂无法核回目标对照的完整双幅')
        return ComparisonImages(receipt, images)
    try:
        images = tuple(join_frame_chunks(frame, _frame_chunks(stations[frame.station], exchange, frame,
                                                              request.attempt, chunk_size))
                       for frame in request.frames)
    except (ChunkUnavailable, ValueError) as exc:
        raise BusinessError(503, 'unavailable', '暂无法核回原对照的完整双幅') from exc
    return ComparisonImages(receipt, images)
