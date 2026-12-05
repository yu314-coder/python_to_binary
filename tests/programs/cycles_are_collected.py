"""What only a cycle keeps alive is freed while a loop runs.

A class is such a thing. CPython's collector is scheduled by allocation and
run by the interpreter loop, which a compiled program never enters by itself.
"""

import gc


def classes(count):
    for n in range(count):
        class Made:
            pass
    return sum(
        1
        for one in gc.get_objects()
        if isinstance(one, type) and one.__name__ == "Made"
    )


def trees(count):
    class Node:
        def __init__(self, parent):
            self.parent = parent
            self.children = []
            if parent is not None:
                parent.children.append(self)

    turn = 0
    while turn < count:
        turn += 1
        root = Node(None)
        Node(Node(root))
    return sum(1 for one in gc.get_objects() if isinstance(one, Node))


print(classes(20000) < 10000)
print(trees(20000) < 30000)
