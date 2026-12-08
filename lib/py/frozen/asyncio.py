# asyncio: cooperative tasks over coroutines (async def, await).
# run create_task sleep sleep_ms gather wait_for wait_for_ms Event Lock
# get_event_loop current_task CancelledError TimeoutError.
# A coroutine is a generator; what reaches the scheduler from its awaits:
# None (run again), an int (a ticks_ms deadline), an object with a list
# `waiters` (park there until woken), or (object, deadline).
import time, sys

class CancelledError(BaseException):
    pass

class TimeoutError(Exception):
    pass

_q = []
_cur = [None]
_stop = [False]

def _ready(t):
    t.sleeping = False
    if not t.inq:
        t.inq = True
        _q.append(t)

def _wake(waiters):
    while waiters:
        t = waiters.pop(0)
        t.parked = None
        _ready(t)

def _unpark(t):
    if t.parked is not None:
        if t in t.parked:
            t.parked.remove(t)
        t.parked = None

class Task:
    def __init__(self, coro):
        self.coro = coro
        self._done = False
        self._res = None
        self._exc = None
        self._seen = False
        self._cancel = False
        self.wake = 0
        self.sleeping = False
        self.inq = False
        self.parked = None
        self.waiters = []

    def done(self):
        return self._done

    def cancelled(self):
        return self._done and isinstance(self._exc, CancelledError)

    def result(self):
        self._seen = True
        if self._exc is not None:
            raise self._exc
        return self._res

    def exception(self):
        self._seen = True
        return self._exc

    def cancel(self):
        if self._done:
            return False
        self._cancel = True
        _unpark(self)
        _ready(self)
        return True

    def __iter__(self):
        while not self._done:
            yield self
        return self.result()

    __await__ = __iter__

def create_task(coro):
    if isinstance(coro, Task):
        return coro
    t = Task(coro)
    _ready(t)
    return t

ensure_future = create_task

def current_task():
    return _cur[0]

def _step(t):
    _cur[0] = t
    try:
        if t._cancel:
            t._cancel = False
            r = t.coro.throw(CancelledError())
        else:
            r = next(t.coro)
    except StopIteration as e:
        t._res = e.value
        t._done = True
    except BaseException as e:
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            _cur[0] = None
            raise
        t._exc = e
        t._done = True
    _cur[0] = None
    if t._done:
        if t._exc is not None and not t.waiters and not t._main and not isinstance(t._exc, CancelledError):
            print('Task exception was never retrieved')
            sys.print_exception(t._exc)
        _wake(t.waiters)
        return
    if r is None:
        _ready(t)
        return
    if isinstance(r, tuple):
        t.wake = r[1]
        r = r[0]
        t.sleeping = True
        t.inq = True
        _q.append(t)
    elif isinstance(r, int):
        t.wake = r
        t.sleeping = True
        t.inq = True
        _q.append(t)
        return
    t.parked = r.waiters
    r.waiters.append(t)

Task._main = False

def _loop(main):
    while True:
        if main is not None and main._done:
            return
        if _stop[0]:
            _stop[0] = False
            return
        if not _q:
            if main is None:
                return
            raise RuntimeError('asyncio: every task waits for another (deadlock)')
        # one pass: the tasks that are ready, in their order, then the
        # sleepers whose time has come, the earliest deadline first
        now = time.ticks_ms()
        near = None
        due = []
        run = []
        for _ in range(len(_q)):
            t = _q.pop(0)
            if t.sleeping:
                d = time.ticks_diff(t.wake, now)
                if d > 0:
                    _q.append(t)
                    if near is None or d < near:
                        near = d
                    continue
                due.append((d, len(due), t))
            else:
                run.append(t)
        if due:
            due.sort()
            for e in due:
                run.append(e[2])
        for t in run:
            t.sleeping = False
            t.inq = False
        for t in run:
            if not t.inq:
                _unpark(t)
                _step(t)
        if not run and near is not None:
            time.sleep_ms(near)

def run(coro):
    t = create_task(coro)
    t._main = True
    _loop(t)
    return t.result()

def sleep_ms(ms, result=None):
    if ms > 0:
        yield time.ticks_add(time.ticks_ms(), int(ms))
    else:
        yield None
    return result

def sleep(s, result=None):
    return sleep_ms(int(s * 1000), result)

def gather(*aws, return_exceptions=False):
    ts = [create_task(a) for a in aws]
    out = []
    try:
        for t in ts:
            while not t._done:
                yield t
            t._seen = True
            if t._exc is None:
                out.append(t._res)
            elif return_exceptions:
                out.append(t._exc)
            else:
                raise t._exc
    except CancelledError:
        for t in ts:
            t.cancel()
        raise
    return out

def wait_for_ms(aw, ms):
    t = create_task(aw)
    end = time.ticks_add(time.ticks_ms(), int(ms))
    try:
        while not t._done:
            if time.ticks_diff(end, time.ticks_ms()) <= 0:
                t.cancel()
                while not t._done:
                    yield t
                raise TimeoutError()
            yield (t, end)
    except CancelledError:
        t.cancel()
        raise
    return t.result()

def wait_for(aw, timeout):
    if timeout is None:
        return create_task(aw).__iter__()
    return wait_for_ms(aw, int(timeout * 1000))

class Event:
    def __init__(self):
        self.state = False
        self.waiters = []

    def is_set(self):
        return self.state

    def set(self):
        self.state = True
        _wake(self.waiters)

    def clear(self):
        self.state = False

    def wait(self):
        while not self.state:
            yield self
        return True

class Lock:
    def __init__(self):
        self._held = False
        self.waiters = []

    def locked(self):
        return self._held

    def acquire(self):
        while self._held:
            yield self
        self._held = True
        return True

    def release(self):
        if not self._held:
            raise RuntimeError('Lock not acquired')
        self._held = False
        if self.waiters:
            t = self.waiters.pop(0)
            t.parked = None
            _ready(t)

class Loop:
    def create_task(self, coro):
        return create_task(coro)

    def run_until_complete(self, aw):
        return run(aw)

    def run_forever(self):
        _loop(None)

    def stop(self):
        _stop[0] = True

    def close(self):
        pass

    def is_running(self):
        return _cur[0] is not None

_the_loop = Loop()

def get_event_loop():
    return _the_loop

def new_event_loop():
    while _q:
        _q.pop().inq = False
    return _the_loop

get_running_loop = get_event_loop
