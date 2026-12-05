# a pystone-like mix without classes: records as lists, string compare,
# procedure calls, array writes
IDENT1, IDENT2, IDENT3 = 1, 2, 3

def proc7(a, b):
    return a + 2 + b

def proc8(arr1, arr2, i1, i2):
    loc = i1 + 5
    arr1[loc] = i2
    arr1[loc + 1] = arr1[loc]
    arr1[loc + 30] = loc
    for idx in range(loc, loc + 2):
        arr2[loc * 51 + idx] = loc
    arr2[loc * 51 + loc - 1] += 1
    return loc

def func1(c1, c2):
    if c1 != c2:
        return IDENT1
    return IDENT2

def func2(s1, s2):
    il = 1
    while il <= 1:
        if func1(s1[il], s2[il + 1]) == IDENT1:
            il += 1
    return s1 > s2

arr1 = [0] * 51
arr2 = [0] * (51 * 51)
s1 = "DHRYSTONE PROGRAM, 1'ST STRING"
s2 = "DHRYSTONE PROGRAM, 2'ND STRING"
total = 0
for loop in range(5000):
    i1 = 2
    i2 = 3
    while i1 < i2:
        i3 = 5 * i1 - i2
        i3 = proc7(i1, i2)
        i1 += 1
    proc8(arr1, arr2, i1, i3)
    b = func2(s1, s2)
    total += i3 + (1 if b else 0)
print(total, arr1[8], arr2[8 * 51 + 9])
