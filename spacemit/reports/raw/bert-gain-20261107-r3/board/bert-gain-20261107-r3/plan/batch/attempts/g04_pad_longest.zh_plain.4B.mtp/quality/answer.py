def pad_longest(left, right, fill):
    result = []
    max_len = max(len(left), len(right))
    for i in range(max_len):
        l_val = left[i] if i < len(left) else fill
        r_val = right[i] if i < len(right) else fill
        result.append((l_val, r_val))
    return result