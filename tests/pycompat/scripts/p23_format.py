for t in [0.5, 12.345, -3.0]:
    print("{:8.2f}|{:<8.1f}|{:+.1f}".format(t, t, t))
print("{0} {1} {0}".format("a", "b"))
print("{:>5d} {:x} {:X} {:o}".format(42, 255, 255, 8))
print("%5s|%-5s|%05d" % ("ab", "cd", 42))
print("%s %r" % ("x", "x"))
v = 3.14159
print(f"{v:.3f} {v!r} {'q'}")
print(str(1.5), str(2.0), str(1e20), 1 / 3)
print(repr("a'b"), repr([1, "x"]))
