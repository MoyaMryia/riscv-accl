def pad_longest(left, right, fill):
    result = []
    for i in range(max(len(left), len(right))):
        if i < len(left):
            result.append((left[i], right[i]))
        else:
            result.append((fill, right[i]))
        if i < len(right):
            result.append((left[i], fill))
        else:
            result.append((left[i], fill))
    return result