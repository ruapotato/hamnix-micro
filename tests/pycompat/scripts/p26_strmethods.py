line = "  temp=21.5;hum=40;  "
parts = line.strip().split(";")
cfg = {}
for p in parts:
    if "=" in p:
        k, v = p.split("=")
        cfg[k] = float(v)
print(sorted(cfg.items()))
print("abc".isalpha(), "123".isdigit(), "AB".isupper(), " ".isspace())
print("Hello World".count("o"), "hello".upper(), "Hello World".lower())
print("a-b-c".rsplit("-", 1), "x".join("abc"), "abc".index("c"))
print("CSV,line,here".lower().split(","), "tab\tsep".split())
print("%s" % "".join(reversed("stressed")))
