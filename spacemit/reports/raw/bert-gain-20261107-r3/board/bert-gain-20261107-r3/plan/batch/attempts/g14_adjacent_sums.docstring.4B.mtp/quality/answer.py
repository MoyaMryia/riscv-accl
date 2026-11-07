def adjacent_sums(values):
    """返回相邻两项之和组成的列表。结果长度比 values 少 1。少于两项的输入返回空列表。只处理整数。函数不得修改 values。"""
    if len(values) < 2:
        return []
    return [values[i] + values[i + 1] for i in range(len(values) - 1)]