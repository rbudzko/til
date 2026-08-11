"""Fractional indexing - ordering a list so that reordering costs one write.

Store each element's position as a value *between* its neighbours instead of as
an array slot. Moving an element then rewrites that one element's index and
touches nothing else, where an array would have to shift every position after
the move.

The cost is that index space runs out. Halving the gap between two doubles works
about 50 times before there is nothing left in between; real implementations use
arbitrary-precision strings (Figma uses base 95) instead of floats. Here that
limit is left in place and raised loudly, because it is the interesting part.

This is the single-authority version: one chain, one writer. See README.md for
what that deliberately does not cover.

Requires Python 3.10+ (`slots=True`, `insort(key=...)`).

    python frac_idx.py              # run the walkthrough
    python -m doctest frac_idx.py   # run the tests
"""

from dataclasses import dataclass
from bisect import bisect_right, insort


@dataclass(frozen=True, slots=True)
class FractionalElement:
    value: str
    index: float


class FractionalChain:

    START = FractionalElement("<START>", 0.0)
    END = FractionalElement("<END>", 1.0)

    def __init__(self):
        self.chain = []

    def push(self, value) -> FractionalElement:
        """Append a new element after the last one in the chain.

        >>> chain = FractionalChain()
        >>> chain.push("A").index
        0.5
        >>> chain.push("B").index
        0.75
        >>> chain.values()
        ['A', 'B']
        """

        if len(self.chain) > 0:
            return self.add(self.chain[-1], self.END, value)

        return self.add(self.START, self.END, value)

    def add(self, left, right, value) -> FractionalElement:
        """Insert `value` between `left` and `right`.

        >>> chain = FractionalChain()
        >>> a = chain.push("A")
        >>> b = chain.push("B")
        >>> chain.add(a, b, "X").index
        0.625
        >>> chain.values()
        ['A', 'X', 'B']
        """

        idx = self._idx(left, right)
        element = FractionalElement(value, idx)
        insort(self.chain, element, key=lambda el: el.index)

        return element

    def remove(self, element) -> FractionalElement:
        """Remove `element` from the chain.

        >>> chain = FractionalChain()
        >>> a = chain.push("A")
        >>> b = chain.push("B")
        >>> chain.remove(a).value
        'A'
        >>> chain.values()
        ['B']
        """

        self.chain.remove(element) # O(n) - real solution would use a balanced tree for O(log n) removal.
        return element

    def move(self, element, left, right) -> FractionalElement:
        """Reposition `element` between `left` and `right`.

        Equivalent to remove + add. In an array that rewrites every position
        after the move; here it rewrites exactly one index - which is the point.

        Returns a new element, because elements are immutable: rebind your
        handle, the old one is stale.

        >>> chain = FractionalChain()
        >>> a, b, c = chain.push("A"), chain.push("B"), chain.push("C")
        >>> before = {el.value: el.index for el in chain.chain}
        >>> c = chain.move(c, a, b)
        >>> chain.values()
        ['A', 'C', 'B']

        Only C's index changed - A and B kept the ones they already had:

        >>> [el.value for el in chain.chain if before[el.value] != el.index]
        ['C']

        An element cannot bound its own move:

        >>> chain.move(c, c, b)
        Traceback (most recent call last):
            ...
        ValueError: cannot move an element relative to itself
        """

        if element in (left, right):
            raise ValueError("cannot move an element relative to itself")

        self.remove(element) # Removed first, so it cannot bound its own destination.
        try:
            return self.add(left, right, element.value)
        except OverflowError:
            insort(self.chain, element, key=lambda el: el.index) # Restore on failure.
            raise

    def values(self) -> list:
        """The values in chain order.

        >>> chain = FractionalChain()
        >>> _ = chain.push("A"), chain.push("B")
        >>> chain.values()
        ['A', 'B']
        """

        return [el.value for el in self.chain]

    def _idx(self, left, right):
        """Pick an index strictly between `left` and `right`.

        `right` is only an upper bound: if other elements already sit in the gap,
        the nearest one wins, so the new element lands immediately after `left`.

        >>> chain = FractionalChain()
        >>> a, b, c = chain.push("A"), chain.push("B"), chain.push("C")
        >>> chain._idx(a, c)                      # B is in the way, so B is the bound
        0.625
        >>> chain._idx(a, b) == chain._idx(a, c)
        True

        Halving a gap cannot go on forever:

        >>> chain = FractionalChain()
        >>> a, b = chain.push("A"), chain.push("B")
        >>> fits = 0
        >>> try:
        ...     while True:
        ...         _ = chain.add(a, b, "x")
        ...         fits += 1
        ... except OverflowError:
        ...     pass
        >>> 45 < fits < 60
        True
        """

        i = bisect_right(self.chain, left.index, key=lambda el: el.index)
        upper = min(right.index, self.chain[i].index) if i < len(self.chain) else right.index

        idx = (left.index + upper) / 2.0 # Dangerous with doubles - replace with string representing BASE_N system.
        if not left.index < idx < upper:
            raise OverflowError(f"no room left between {left.index!r} and {upper!r}")

        return idx

    def __str__(self):
        return f"{self.chain}"


AXIS_WIDTH = 60


def _axis(chain):
    """Draw the elements as marks on the 0.0 - 1.0 number line.

    Shows what the indices actually are: positions in a continuum, not slots.
    Marks are nudged right when two round to the same column, so this is a
    sketch of the spacing rather than an exact plot.

    >>> chain = FractionalChain()
    >>> _ = chain.push("A")
    >>> _axis(chain).count("A")
    1
    """

    slots = ["-"] * (AXIS_WIDTH + 1)
    for el in chain.chain:
        col = round(el.index * AXIS_WIDTH)
        while col < len(slots) and slots[col] != "-":
            col += 1
        if col < len(slots):
            slots[col] = el.value[0]

    return "0.0 |" + "".join(slots) + "| 1.0"


def _indices(chain, changed=()):
    """List each value with its index, starring the ones that just changed.

    >>> chain = FractionalChain()
    >>> _ = chain.push("A")
    >>> _indices(chain)
    'A=0.5'
    """

    return "  ".join(
        f"{el.value}={el.index!r}{'*' if el.value in changed else ''}"
        for el in chain.chain
    )


def _heading(number, title, requested):
    print(f"\n{number}. {title}")
    print(f"   requested  {requested}")


def _result(chain, changed=()):
    print(f"   order      {chain.values()}")
    print(f"   indices    {_indices(chain, changed)}")
    print(f"   {_axis(chain)}")


def _note(*lines):
    for i, line in enumerate(lines):
        print(f"   {'note' if i == 0 else '':<10} {line}")


# Each demo below builds its own chain, so it can be read - or run - on its own.

def demo_append(number):
    """Appending crowds the indices toward END, because each push halves what is left."""

    _heading(number, "Append three elements", 'push("A"), push("B"), push("C")')

    chain = FractionalChain()
    chain.push("A")
    chain.push("B")
    chain.push("C")

    _result(chain)
    _note("every push takes the midpoint between the last element and END,",
          "so the gaps halve: 0.5, then 0.75, then 0.875")


def demo_insert_and_remove(number):
    """Inserting and removing leaves every other element's index untouched."""

    _heading(number, "Insert between two neighbours, then remove one",
             'add(A, B, "X"), remove(B), add(A, X, "Y")')

    chain = FractionalChain()
    a = chain.push("A")
    b = chain.push("B")
    chain.push("C")

    x = chain.add(a, b, "X")
    chain.remove(b)
    chain.add(a, x, "Y")

    _result(chain)
    _note("B is gone and 0.75 is free again, but A, C and X kept the",
          "indices they were given - no renumbering happened")


def demo_wide_bounds(number):
    """`right` is only an upper bound: the nearest occupied gap wins."""

    _heading(number, "Bounds that are not adjacent", 'add(A, C, "W")')

    chain = FractionalChain()
    a = chain.push("A")
    b = chain.push("B")
    c = chain.push("C")

    w = chain.add(a, c, "W")

    _result(chain)
    _note(f"plain midway A..C would be {(a.index + c.index) / 2.0!r}, which is past B.",
          f"W got {w.index!r} instead - it lands immediately after A, because B",
          f"({b.index!r}) becomes the real upper bound. The caller anchored on A,",
          "so honouring A is honouring the request.")


def demo_reorder(number):
    """The payoff: moving an element rewrites exactly one index."""

    _heading(number, "Reorder - the payoff", "move(C, A, W)")

    chain = FractionalChain()
    a = chain.push("A")
    b = chain.push("B")
    c = chain.push("C")
    w = chain.add(a, b, "W")

    before = {el.value: el.index for el in chain.chain}
    chain.move(c, a, w)
    changed = [el.value for el in chain.chain if before[el.value] != el.index]

    _result(chain, changed)
    _note(f"C travelled from last to second. Indices rewritten: {changed} (marked *).",
          "Everything else kept its index. An array would have shifted every",
          "position after the move - this is the whole reason to bother.")


def demo_exhaustion(number):
    """Halving a float gap runs out, and the code says so instead of corrupting order."""

    _heading(number, "The limit - insert between the same two elements forever",
             "add(A, B, ...) until it raises")

    chain = FractionalChain()
    a = chain.push("A")
    b = chain.push("B")

    fitted = []
    while True:
        try:
            fitted.append(chain.add(a, b, "x").index)
        except OverflowError as error:
            exhausted = str(error) # Bound here - `as` unbinds the name on block exit.
            break

    for n in (1, 2, 3):
        print(f"   insert #{n:<4}{fitted[n - 1]!r}")
    print(f"   {'...':<15}halving again and again, closing in on {a.index!r}")
    for n in (len(fitted) - 1, len(fitted)):
        print(f"   insert #{n:<4}{fitted[n - 1]!r}")
    print(f"   insert #{len(fitted) + 1:<4}OverflowError: {exhausted}")

    _note(f"{len(fitted)} inserts fit one gap before doubles ran out. Not a comfortable",
          "margin - that is one user hammering the same spot for a minute.",
          "Real implementations index with arbitrary-precision strings",
          "(Figma uses base 95) so 'between' can always add one more character.")


DEMOS = (demo_append, demo_insert_and_remove, demo_wide_bounds, demo_reorder,
         demo_exhaustion)


def main():
    print("=" * 72)
    print("Fractional indexing - what each operation does to the indices")
    print("=" * 72)

    for number, demo in enumerate(DEMOS, start=1):
        demo(number)


if __name__ == "__main__":
    main()
