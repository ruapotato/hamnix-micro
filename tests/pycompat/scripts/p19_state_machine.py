IDLE, RUN, STOP = 0, 1, 2
names = {IDLE: "idle", RUN: "run", STOP: "stop"}
events = ["go", "tick", "tick", "halt", "go"]
state = IDLE
ticks = 0
for ev in events:
    if state == IDLE and ev == "go":
        state = RUN
    elif state == RUN and ev == "tick":
        ticks += 1
    elif state == RUN and ev == "halt":
        state = STOP
    print(ev, "->", names[state])
print("ticks", ticks)
