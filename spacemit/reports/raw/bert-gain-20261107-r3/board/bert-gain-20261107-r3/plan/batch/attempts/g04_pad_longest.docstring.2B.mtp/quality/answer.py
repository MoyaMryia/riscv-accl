def pad_longest(left, right, fill):
    """
    按位置把两个列表配成二元组。配对在较长的列表结束时停止。
    较短的列表缺少的位置用 fill 补齐。返回二元组的列表。
    两个空列表返回空列表。函数不得修改两个输入。
    """
    if not left:
        return []
    if not right:
        return [(l, fill) for l in left]
    
    max_len = max(len(left), len(right))
    result = []
    for i in range(max_len):
        if i < len(left):
            result.append((left[i], right[i]))
        else:
            result.append((left[i], fill))
    return result