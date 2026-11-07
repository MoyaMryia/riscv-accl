def split_total(total, parts):
    if parts <= 0:
        raise ValueError("parts must be a positive integer")
    if not isinstance(total, int) or total < 0:
        raise ValueError("total must be a non-negative integer")
    
    base = total // parts
    remainder = total % parts
    
    result = []
    for i in range(parts):
        if i < remainder:
            result.append(base + 1)
        else:
            result.append(base)
    
    return result