import re
m = re.match(r"(\w+)=(\d+)", "temp=23 C")
print(m.group(1), int(m.group(2)) + 1, re.findall(r"\d+", "a1 b22 c333"), re.sub(r"\s+", "_", "a  b c"), re.split(",\\s*", "x, y,z"))
