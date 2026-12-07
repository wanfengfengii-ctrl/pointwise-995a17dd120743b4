from dataclasses import dataclass
from hashlib import sha256


@dataclass(frozen=True)
class FrameRef:
    frame_id: str
    lesson: str
    trigger: str
    mount: str
    station: str
    slot: int
    width: int
    height: int
    digest: str

    @property
    def size(self):
        return self.width * self.height

    def public(self):
        return {
            'frame_id': self.frame_id, 'lesson': self.lesson, 'trigger': self.trigger,
            'mount': self.mount, 'station': self.station, 'width': self.width, 'height': self.height,
        }


def validate_gray_frame(width, height, pixels):
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise ValueError('图像尺寸须为正整数')
    if not isinstance(pixels, bytes) or len(pixels) != width * height:
        raise ValueError('图像字节数与尺寸不符')


def frame_digest(pixels):
    return sha256(pixels).hexdigest()


def verify_frame_bytes(frame, pixels):
    validate_gray_frame(frame.width, frame.height, pixels)
    if frame_digest(pixels) != frame.digest:
        raise ValueError('完整字节与原片摘要不符')
