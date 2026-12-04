# a few lines in the style of pystone: records, strings, arithmetic
def proc(rec, n):
    rec[0] = rec[0] + n
    rec[1] = rec[1] * 2 % 997
    return rec
recs = [[i, i + 1] for i in range(5)]
for loop in range(20):
    for r in recs:
        proc(r, loop)
print(recs)
s1 = "DHRYSTONE PROGRAM, 1'ST STRING"
s2 = "DHRYSTONE PROGRAM, 2'ND STRING"
print(s1 < s2, s1[:9] == s2[:9])
