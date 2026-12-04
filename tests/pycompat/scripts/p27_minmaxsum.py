data = [3, -1, 4, 1, -5, 9, 2, -6]
print(sum(data), max(data), min(data), sum(abs(x) for x in data))
pos = [x for x in data if x > 0]
print(pos, len(pos), sum(pos) / len(pos))
print(sorted(data)[len(data) // 2])
print(list(map(abs, data)))
print([x if x > 0 else 0 for x in data])
