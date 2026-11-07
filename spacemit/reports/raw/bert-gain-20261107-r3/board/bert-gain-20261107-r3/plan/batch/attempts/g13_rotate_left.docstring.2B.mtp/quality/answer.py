def rotate_left(values, shift):
    if not values:
        return []
    n = len(values)
    shift = shift % n
    if shift < 0:
        shift = shift % n + n
    return values[shift:] + values[:shift]