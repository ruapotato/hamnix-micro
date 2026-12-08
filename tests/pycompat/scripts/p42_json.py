# json: what scripts do with it (CPython's output is the reference)
import json

data = {"name": "hamnix", "n": 42, "pi": 3.14159, "ok": True, "none": None,
        "list": [1, 2.5, "three", [4, {"five": 5}]], "nested": {"a": {"b": []}}, "neg": -7, "big": 1e100, "small": 1.5e-7}
s = json.dumps(data)
print(s)
back = json.loads(s)
print(back == data, sorted(back.keys()))
print(json.dumps([]), json.dumps({}), json.dumps("a\"b\\c\n\t\x01"), json.dumps("é€"), json.dumps(None), json.dumps(False))
print(json.dumps({"a": 1, "b": [1, 2]}, separators=(",", ":")))
print(json.dumps({"a": [1, {"b": 2}], "c": {}}, indent=2))
print(json.dumps({1: "one", 2.5: "f", True: "t", None: "n"}))
print(json.dumps((1, 2)), json.dumps([float("inf"), -float("inf")]))
print(json.loads(' { "a" : [ 1 , 2 , { "b" : null } ] , "c" : "x\\ny\\u0041\\u00e9" , "d" : -1.5e3 , "e" : true , "f" : false } '))
print(json.loads("[]"), json.loads("{}"), json.loads('"s"'), json.loads("12"), json.loads("-0.5"), json.loads("1E2"), json.loads("null"))
print(json.loads('"\\ud83d\\ude00"') == "\U0001F600", json.loads(b'{"k": [1]}'), json.loads('"a\\/b"'))
for bad in ('{"a": }', "[1, 2", "{'a': 1}", "", "[1] x", '{"a" 1}', "nul", '"abc', "[1,]"):
    try:
        json.loads(bad)
        print("no error for", repr(bad))
    except ValueError:
        print("ValueError")
try:
    json.dumps({"a": {1, 2}})
except TypeError:
    print("TypeError")
try:
    json.dumps({(1, 2): 3})
except TypeError:
    print("TypeError")

class F:
    def __init__(self):
        self.t = ""
    def write(self, x):
        self.t += x
    def read(self):
        return self.t
f = F()
json.dump({"x": [1, 2, 3]}, f)
print(f.t, json.load(f))
import json as ujson
print(ujson.loads(ujson.dumps([1, "a"])))
r = json.loads(json.dumps({"v": [0.1, 1.0, 100.0, 1e-5, 123456789.125]}))
print(r)
