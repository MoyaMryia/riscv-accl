def parse_records(lines):
    result = []
    for line in lines:
        if not line.strip():
            continue
        if '=' not in line:
            raise ValueError("没有等号的行")
        key, _, value = line.partition('=')
        if not key:
            raise ValueError("键为空的行")
        result.append((key, value))
    return result