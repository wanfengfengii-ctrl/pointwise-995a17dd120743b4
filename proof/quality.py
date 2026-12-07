from dataclasses import dataclass

from proof.histogram import GRAY_LEVEL_COUNT, count_gray_levels, nonzero_range


@dataclass(frozen=True)
class GrayProof:
    counts: tuple[int, ...]
    minimum: int
    maximum: int

    def public(self):
        return {'counts': list(self.counts), 'minimum': self.minimum, 'maximum': self.maximum}


def validate_proof_counts(width, height, counts):
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise ValueError('校样尺寸无效')
    if len(counts) != GRAY_LEVEL_COUNT or any(type(count) is not int or count < 0 for count in counts):
        raise ValueError('校样须有 256 档非负整数频数')
    if sum(counts) != width * height:
        raise ValueError('校样频数总计与尺寸不符')
    return GrayProof(tuple(counts), *nonzero_range(counts))


def compute_gray_proof(width, height, pixels):
    return validate_proof_counts(width, height, count_gray_levels(pixels))
