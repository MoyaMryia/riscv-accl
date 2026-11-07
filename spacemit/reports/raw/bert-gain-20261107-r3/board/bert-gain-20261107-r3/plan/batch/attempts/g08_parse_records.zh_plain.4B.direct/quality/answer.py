def parse_records(lines):
    result = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if '=' not in line:
            raise ValueError(f"Line '{line}' does not contain '='")
        key, value = line.split('=', 1)
        if not key:
            raise ValueError(f"Line '{line}' has an empty key")
        result.append((key, value))
    return result