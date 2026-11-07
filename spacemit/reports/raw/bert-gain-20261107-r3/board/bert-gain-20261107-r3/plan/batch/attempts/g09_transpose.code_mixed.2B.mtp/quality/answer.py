def transpose(matrix):
    if not matrix:
        return []
    rows = len(matrix)
    if rows == 0:
        return []
    cols = len(matrix[0])
    if not all(len(row) == cols for row in matrix):
        raise ValueError("各行的长度必须相同")
    return [[matrix[i][j] for i in range(rows)] for j in range(cols)]