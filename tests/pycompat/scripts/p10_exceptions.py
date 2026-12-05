def div(a, b):
    try:
        return a / b
    except ZeroDivisionError:
        return None

print(div(6, 3), div(1, 0))

try:
    int("abc")
except ValueError:
    print("ValueError")

try:
    [1, 2][5]
except IndexError:
    print("index")
finally:
    print("finally")

class SensorError(Exception):
    pass

def read():
    raise SensorError("no ack")

try:
    read()
except SensorError as e:
    print("caught", e)

try:
    d = {}
    d["k"]
except KeyError:
    print("key")

try:
    raise ValueError("bad")
except (TypeError, ValueError) as e:
    print(type(e).__name__, e)
