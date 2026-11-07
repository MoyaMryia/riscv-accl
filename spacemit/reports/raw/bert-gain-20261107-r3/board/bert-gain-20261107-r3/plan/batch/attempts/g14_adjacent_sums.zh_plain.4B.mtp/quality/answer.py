def adjacent_sums(values):
    if len(values) < 2:
        return []
    result = []
    for i in range(len(values) - 1):
        result.append(values[i] + values[i + 1])
    return result