def counts_sorted(values):
    if not values:
        return []
    
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    
    sorted_items = sorted(counts.items())
    return sorted_items