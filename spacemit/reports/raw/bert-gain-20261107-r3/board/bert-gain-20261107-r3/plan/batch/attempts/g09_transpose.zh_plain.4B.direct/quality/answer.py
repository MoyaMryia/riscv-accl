def transpose(matrix):
    if not matrix:
        return []
    
    if not matrix[0]:
        return []
    
    rows = len(matrix)
    cols = len(matrix[0])
    
    for row in matrix:
        if len(row) != cols:
            raise ValueError("各行的长度必须相同")
    
    result = []
    for c in range(cols):
        new_row = []
        for r in range(rows):
            new_row.append(matrix[r][c])
        result.append(new_row)
    
    return result