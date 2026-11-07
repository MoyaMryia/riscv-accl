def extract_digits(text):
    result = []
    for char in text:
        if char.isdigit():
            result.append(int(char))
    return result