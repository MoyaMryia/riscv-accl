def parse_records(lines):
    """解析形如 键=值 的字符串列表，返回二元组的列表，顺序与输入一致。空行跳过。没有等号的行抛出 ValueError。键为空的行也抛出 ValueError。值保留等号后的全部内容。函数不得修改 lines。"""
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