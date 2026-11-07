def transpose(matrix):
    if not matrix:
        return []
    if not matrix[0]:
        return []
    if len(matrix[0]) != len(matrix):
        raise ValueError("各行的长度必须相同")
    return [[matrix[i][j] for i in range(len(matrix))] for j in range(len(matrix[0]))]