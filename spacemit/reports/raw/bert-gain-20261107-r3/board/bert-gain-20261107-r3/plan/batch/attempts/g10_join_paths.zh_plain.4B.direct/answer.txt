def join_paths(parts):
    if not parts:
        return ""
    result = []
    for part in parts:
        if part == "" or part == ".":
            continue
        elif part == "..":
            result.append(part)
        else:
            result.append(part)
    return "".join(result)