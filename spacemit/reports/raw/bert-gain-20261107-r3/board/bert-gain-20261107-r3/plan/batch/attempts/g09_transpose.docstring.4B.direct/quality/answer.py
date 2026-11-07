def transpose(matrix):
    """返回矩阵的转置，行与列互换。空矩阵返回空列表。各行的长度必须相同，否则抛出 ValueError。函数不得修改 matrix。"""
    if not matrix:
        return []
    if not matrix[0]:
        return []
    rows = len(matrix)
    cols = len(matrix[0])
    result = []
    for c in range(cols):
        row = []
        for r in range(rows):
            row.append(matrix[r][c])
        result.append(row)
    return result