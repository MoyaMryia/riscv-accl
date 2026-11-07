def counts_sorted(values):
    """统计每个值出现的次数，返回按值升序排列的 [值，次数] 二元组列表。"""
    if not values:
        return []
    counts = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return sorted(counts.items())