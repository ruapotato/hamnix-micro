import json
d = json.loads('{"a": [1, 2.5, "x", null, true], "b": {"c": "d\\n"}}')
s = json.dumps(d)
print(len(s), json.loads(s) == d, d["a"][1] + 1, sorted(d))
