def count_letter(text, letter):
    if len(letter) != 1:
        raise ValueError("letter must be a string of length 1")
    return text.count(letter)