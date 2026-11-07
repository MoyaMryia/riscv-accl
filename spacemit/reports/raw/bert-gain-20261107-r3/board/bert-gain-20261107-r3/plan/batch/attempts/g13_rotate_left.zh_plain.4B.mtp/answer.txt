def rotate_left(values, shift):
    if not values:
        return []
    n = len(values)
    shift = shift % n
    return values[shift:] + values[:shift]