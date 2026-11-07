def join_paths(parts):
    """
    将字符串列表拼成路径。空字符串和 '.' 片段丢弃。剩余片段用单个斜杠连接。
    结果去掉首尾斜杠。 '..' 片段原样保留。空输入返回空字符串。
    函数不得修改 parts。
    """
    if not parts:
        return ""
    result = []
    for p in parts:
        if p == "":
            continue
        if p == ".":
            continue
        if p == "..":
            if result:
                result.pop()
            continue
        result.append(p)
    if not result:
        return ""
    return "/".join(result)[1:]