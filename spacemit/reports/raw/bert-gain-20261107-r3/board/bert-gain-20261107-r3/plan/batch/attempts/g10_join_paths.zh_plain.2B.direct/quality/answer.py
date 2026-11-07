def join_paths(parts):
    if not parts:
        return ""
    result = []
    for p in parts:
        if p == "":
            continue
        if p == ".":
            continue
        if p == "..":
            continue
        result.append(p)
    if not result:
        return ""
    if len(result) == 1:
        return result[0]
    return "/".join(result)[1:]