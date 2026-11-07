def join_paths(parts):
    result = []
    for part in parts:
        if part == '' or part == '.':
            continue
        elif part == '..':
            result.append(part)
        else:
            if result and result[-1] == '..':
                result.append(part)
            else:
                result.append(part)
    
    if not result:
        return ''
    
    path_parts = []
    for i in range(len(result)):
        if i == 0:
            if result[i] == '..':
                path_parts.append(result[i])
            else:
                path_parts.append(result[i])
        elif i == len(result) - 1:
            if result[i] == '..':
                path_parts.append(result[i])
            else:
                path_parts.append(result[i])
        else:
            if result[i] == '..':
                path_parts.append(result[i])
            else:
                path_parts.append(result[i])
    
    return '/'.join(path_parts)