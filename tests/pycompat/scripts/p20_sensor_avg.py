readings = [21.0, 21.5, 22.25, 21.75, 23.0, 22.5]
window = 3
avgs = []
for i in range(len(readings) - window + 1):
    chunk = readings[i:i + window]
    avgs.append(sum(chunk) / window)
print(["%.2f" % a for a in avgs])
print("max %.2f min %.2f" % (max(readings), min(readings)))
mean = sum(readings) / len(readings)
var = sum((r - mean) ** 2 for r in readings) / len(readings)
print("mean %.3f var %.4f" % (mean, var))
