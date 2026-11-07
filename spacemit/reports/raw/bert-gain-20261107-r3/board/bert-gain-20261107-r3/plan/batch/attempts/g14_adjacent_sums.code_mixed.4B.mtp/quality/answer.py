def adjacent_sums(values):
    if len(values) < 2:
        return []
    return [values[i] + values[i + 1] for i in range(len(values) - 1)]