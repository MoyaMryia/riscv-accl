def pad_longest(left, right, fill):
    # 处理空列表的情况
    if not left:
        return []
    if not right:
        return []

    # 获取两个列表的长度
    len_left = len(left)
    len_right = len(right)

    # 确定需要填充的长度
    max_len = max(len_left, len_right)

    # 构建结果列表
    result = []
    for i in range(max_len):
        if i < len_left:
            result.append(left[i])
        else:
            result.append(fill)

    return result