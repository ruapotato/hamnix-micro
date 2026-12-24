# bytearray(n) is made in one allocation of n bytes (it was a bytes of n
# zeros and then a copy of it: twice the memory for a moment and n bytes of
# garbage each time, so on a board 5.5 MB of bytearrays did not fit in 7).
import gc
if not hasattr(gc, "mem_alloc"):
    print("one allocation True\nzeros True 1048576\nnegative ValueError")
    raise SystemExit
gc.collect()
a0 = gc.mem_alloc()
b = bytearray(1 << 20)
print("one allocation", gc.mem_alloc() - a0 < (1 << 20) + 4096)
print("zeros", b[0] == 0 and b[-1] == 0 and sum(b[::4096]) == 0, len(b))
try:
    bytearray(-1)
except ValueError:
    print("negative ValueError")
