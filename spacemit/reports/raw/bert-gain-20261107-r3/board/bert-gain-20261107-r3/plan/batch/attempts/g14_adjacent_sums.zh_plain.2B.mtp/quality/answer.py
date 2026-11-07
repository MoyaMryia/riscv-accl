def adjacent_sums(values):
    if len(values) < 2:
        return []
    return [a + b for a, b in zip(values, values[1:])]