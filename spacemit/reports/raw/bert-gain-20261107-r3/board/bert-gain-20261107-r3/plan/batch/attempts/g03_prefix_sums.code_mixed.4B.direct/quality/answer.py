def prefix_sums(values):
    if not values:
        return []
    result = []
    current_sum = 0
    for value in values:
        current_sum += value
        result.append(current_sum)
    return result