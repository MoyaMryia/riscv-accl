def parse_records(lines):
    """
    解析形如 '键=值' 的字符串列表，返回二元组的列表，顺序与输入一致。
    空行跳过。没有等号的行抛出 ValueError。键为空的行也抛出 ValueError。
    值保留等号后的全部内容。
    """
    result = []
    for line in lines:
        if line.strip() == "":
            continue
        if "=" not in line:
            raise ValueError("没有等号的行")
        key, value = line.split("=", 1)
        if not key:
            raise ValueError("键为空的行")
        result.append((key, value))
    return result