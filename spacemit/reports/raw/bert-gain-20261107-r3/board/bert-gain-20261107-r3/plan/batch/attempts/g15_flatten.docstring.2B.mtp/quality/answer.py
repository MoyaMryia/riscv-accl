def flatten(nested):
    """
    递归展开只含列表的嵌套结构，返回元素列表。
    返回顺序与输入顺序一致。
    空列表返回空列表。
    函数不得修改 nested。
    """
    result = []
    for item in nested:
        if isinstance(item, list):
            result.extend(flatten(item))
        else:
            result.append(item)
    return result