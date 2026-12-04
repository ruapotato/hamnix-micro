config = {
    "wifi": {"ssid": "home", "retries": 3},
    "pins": [2, 4, 5],
    "names": {"led": 2, "btn": 4},
}
print(config["wifi"]["ssid"], config["pins"][1], config["names"]["btn"])
config["wifi"]["retries"] += 1
config["pins"].append(12)
print(config["wifi"]["retries"], config["pins"])
for k, v in sorted(config["names"].items()):
    print(k, v)
m = [[1, 2], [3, 4]]
t = [[m[j][i] for j in range(2)] for i in range(2)]
print(t)
