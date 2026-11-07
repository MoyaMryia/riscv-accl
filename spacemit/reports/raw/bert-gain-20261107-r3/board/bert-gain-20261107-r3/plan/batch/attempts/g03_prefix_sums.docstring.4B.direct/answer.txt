def prefix_sums(values):
    """返回前缀和列表，第 i 项等于 values 前 i+1 项之和。空列表返回空列表。只处理整数。函数不得修改 values。"""
    if not values:
        return []
    result = []
    current_sum = 0
    for value in values:
        current_sum += value
        result.append(current_sum)
    return result