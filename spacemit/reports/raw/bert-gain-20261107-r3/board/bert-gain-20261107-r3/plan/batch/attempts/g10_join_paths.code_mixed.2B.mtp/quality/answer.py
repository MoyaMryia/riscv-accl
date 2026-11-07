def join_paths(parts):
    if not parts:
        return ""
    result = []
    for part in parts:
        if part == "" or part == ".":
            continue
        if part == "..":
            if result:
                result.pop()
            continue
        result.append(part)
    if not result:
        return ""
    return "/".join(result)[1:]