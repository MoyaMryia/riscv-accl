def transpose(matrix):
    if not matrix:
        return []
    if not matrix[0]:
        return []
    rows = len(matrix)
    cols = len(matrix[0])
    for row in matrix:
        if len(row) != cols:
            raise ValueError("All rows must have the same length.")
    result = []
    for c in range(cols):
        new_row = []
        for r in range(rows):
            new_row.append(matrix[r][c])
        result.append(new_row)
    return result