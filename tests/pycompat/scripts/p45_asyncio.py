# asyncio: async def, await, tasks, sleep, gather, wait_for, Event, Lock
# (CPython's output is the reference)
import asyncio

log = []

async def worker(name, delay, n):
    for i in range(n):
        await asyncio.sleep(delay)
        log.append("%s%d" % (name, i))
    return name * 2

async def add(a, b):
    await asyncio.sleep(0)
    return a + b

async def boom():
    await asyncio.sleep(0.01)
    raise ValueError("boom")

async def forever(flag):
    try:
        while True:
            await asyncio.sleep(0.01)
    except asyncio.CancelledError:
        flag.append("cancelled")
        raise

async def waiter(ev, out):
    await ev.wait()
    out.append("event seen")

async def locker(lock, name, out):
    await lock.acquire()
    out.append(name + " in")
    await asyncio.sleep(0.01)
    out.append(name + " out")
    lock.release()

async def nothing():
    return 7

async def main():
    print(await add(1, 2), await nothing())
    r = await asyncio.gather(worker("a", 0.03, 3), worker("b", 0.045, 2), add(10, 20))
    print(r, sorted(log))       # (the order of the two workers' turns is the clock's)
    t = asyncio.create_task(worker("c", 0.01, 2))
    print(t.done())
    print(await t, t.done(), t.result())
    try:
        await boom()
    except ValueError as e:
        print("caught", e)
    r = await asyncio.gather(add(1, 1), boom(), return_exceptions=True)
    print(r[0], type(r[1]).__name__)
    try:
        await asyncio.gather(add(1, 1), boom())
    except ValueError:
        print("gather raised")
    flag = []
    f = asyncio.create_task(forever(flag))
    await asyncio.sleep(0.03)
    f.cancel()
    try:
        await f
    except asyncio.CancelledError:
        print("task cancelled", flag, f.cancelled())
    try:
        await asyncio.wait_for(asyncio.sleep(1), 0.02)
    except asyncio.TimeoutError:
        print("timeout")
    print(await asyncio.wait_for(add(2, 3), 1))
    ev = asyncio.Event()
    out = []
    w = asyncio.create_task(waiter(ev, out))
    await asyncio.sleep(0.01)
    print(out, ev.is_set())
    ev.set()
    await w
    print(out, ev.is_set())
    lock = asyncio.Lock()
    out = []
    await asyncio.gather(locker(lock, "x", out), locker(lock, "y", out))
    print(out, lock.locked())
    print(await asyncio.sleep(0, "slept"))
    return "done"

print(asyncio.run(main()))

async def ticker(out):
    for i in range(3):
        out.append(i)
        await asyncio.sleep(0)

async def two():
    out = []
    a = asyncio.create_task(ticker(out))
    b = asyncio.create_task(ticker(out))
    await a
    await b
    return out

print(asyncio.run(two()))
loop = asyncio.new_event_loop()
print(loop.run_until_complete(add(5, 6)))

class Counter:
    def __init__(self):
        self.n = 0
    async def inc(self):
        await asyncio.sleep(0)
        self.n += 1
        return self.n

async def methods():
    c = Counter()
    return [await c.inc(), await c.inc()]

print(asyncio.run(methods()))
