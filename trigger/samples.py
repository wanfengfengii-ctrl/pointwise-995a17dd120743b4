from dataclasses import dataclass

from capture.frame import validate_gray_frame


@dataclass(frozen=True)
class SampleInput:
    width: int
    height: int
    pixels: bytes

    def public(self):
        return {'width': self.width, 'height': self.height, 'gray': list(self.pixels)}


def parse_sample(value):
    if not isinstance(value, dict) or set(value) != {'width', 'height', 'gray'}:
        raise ValueError('图像须包含宽、高和灰度数组')
    gray = value['gray']
    if not isinstance(gray, list) or any(type(pixel) is not int or not 0 <= pixel <= 255 for pixel in gray):
        raise ValueError('灰度须为 0 至 255 的整数数组')
    pixels = bytes(gray)
    validate_gray_frame(value['width'], value['height'], pixels)
    return SampleInput(value['width'], value['height'], pixels)


def render_sample(sample):
    validate_gray_frame(sample.width, sample.height, sample.pixels)
    return sample.pixels
