s = "Hello, MicroPython"
print(len(s), s.upper(), s.lower())
print(s[0], s[-1], s[7:12], s[7:])
print(s.find("Micro"), s.replace("Hello", "Bye"), s.startswith("Hell"))
print(s.split(", "), "-".join(["a", "b", "c"]))
print("  pad  ".strip() + "|", "[" + "x".center(7) + "]", "42".zfill(5))
print("%d items at %.2f each" % (3, 1.5))
print("{} and {}".format("one", "two"), "{:>6}|{:<6}|".format("r", "l"))
name = "led"
val = 3
print(f"{name}={val} {val * 2:03d}")
print("abc" * 3, "b" in "abc", ord("A"), chr(66))
print(str(123) + "4", int("77") + 1, "a,b,,c".split(","))
