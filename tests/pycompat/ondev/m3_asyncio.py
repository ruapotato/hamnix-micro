import asyncio
out = []
async def w(name, ms, n):
    for i in range(n):
        await asyncio.sleep_ms(ms)
        out.append(name + str(i))
    return n
async def main():
    r = await asyncio.gather(w("a", 20, 3), w("b", 50, 2))
    try:
        await asyncio.wait_for(asyncio.sleep(5), 0.05)
    except asyncio.TimeoutError:
        r.append("timeout")
    return r
print(asyncio.run(main()), out)
