"""A worker process is this program, started again, and is not the program.

`multiprocessing` starts one by running `sys.executable` with a command
after `-c`. The module is `__mp_main__` there, so the guard below is false
and a worker does not start workers.
"""

import multiprocessing as mp
import sys
from concurrent.futures import ProcessPoolExecutor

LIMIT = 3


def square(n):
    return n * n + LIMIT


def fails(n):
    raise ValueError(f"bad {n}")


class Scale:
    def __init__(self, k):
        self.k = k

    def __call__(self, n):
        return n * self.k

    def apply(self, n):
        return n + self.k


def report(queue, label):
    queue.put((label, __name__))


def main():
    mp.set_start_method("spawn")
    with mp.Pool(2) as pool:
        print(pool.map(square, range(5)))
        print(pool.map(Scale(10), [1, 2]), pool.apply(Scale(5).apply, (1,)))
        try:
            pool.map(fails, [1])
        except ValueError as error:
            print("raised", error)
    queue = mp.Queue()
    workers = [mp.Process(target=report, args=(queue, i)) for i in range(2)]
    for worker in workers:
        worker.start()
    print(sorted(queue.get(timeout=60) for _ in workers))
    for worker in workers:
        worker.join()
    print([worker.exitcode for worker in workers])
    with ProcessPoolExecutor(max_workers=2) as executor:
        print(list(executor.map(square, [10, 20])))
    print(len(mp.active_children()), __name__)


if __name__ == "__main__":
    main()
