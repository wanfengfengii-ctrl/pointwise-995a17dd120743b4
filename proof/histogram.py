GRAY_LEVEL_COUNT = 256


def count_gray_levels(pixels):
    counts = [0] * GRAY_LEVEL_COUNT
    for value in pixels:
        counts[value] += 1
    return tuple(counts)


def nonzero_range(counts):
    occupied = [level for level, count in enumerate(counts) if count]
    if not occupied:
        raise ValueError('空图没有有效灰度范围')
    return occupied[0], occupied[-1]
