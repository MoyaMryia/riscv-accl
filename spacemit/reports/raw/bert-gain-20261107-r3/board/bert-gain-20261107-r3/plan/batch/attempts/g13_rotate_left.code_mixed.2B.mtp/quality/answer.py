def rotate_left(values, shift):
    if not values:
        return values

    n = len(values)
    shift = shift % n
    if shift < 0:
        shift = n + shift

    return values[shift:] + values[:shift]