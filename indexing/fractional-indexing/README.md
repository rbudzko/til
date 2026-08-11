# TIL: Fractional Indexing

Runnable code under [`frac_idx.py`](frac_idx.py).

```
python frac_idx.py              # the walkthrough
python -m doctest frac_idx.py   # the tests
```

## Collaborative Reordering

I've been struggling to set up a good order of elements in one of the drawing tools we use, because I was collaborating on this order with another person. It was surprising at first, but in a second we realized this is an interesting problem worth solving if you produce such a tool. A problem no one knows if solved well.

One could argue that you can resend the whole copy to an authoritative server every time you modify it, but such a server is forced to reconcile or lock. Locking is annoying if you brainstorm and edit the same list, and reconciling requires some recipe on how to do it as well as costs resources. So if reordering lists is your core, you might save quite a lot of money on proper trade offs here.

This is how I've found [Figma's blog post](https://www.figma.com/blog/realtime-editing-of-ordered-sequences/) on fractional indexing they have adopted for this exact problem. Fractional indexing is about achieving independent edits without locking and expensive reconciliation. It doesn't fix the problem of two users competing for order of the same spot - the same sub list - though.

## Fractional Indexing

Fractional index represents a place in between two points. You can think about it like a scale where you can never store beyond and at the boundary. Natural boundary can be `0` and `1` - it is just a convention, any two values work. What makes the whole thing tick is that there is an infinite amount of numbers in between any two numbers, but we will see this is problematic because of data types limitations in a moment. When we want to store an element we decide in between which two other elements the storage should happen, and find a midpoint that will determine the exact place:

```python
idx = (left.index + right.index) / 2.0
```

The one extra rule is that we are allowed to use the boundaries as neighbours. `START` is `0.0`, `END` is `1.0`. First element gets `0.5`. Insert after it: `0.75`. Insert between those two: `0.625`. In theory there is always room between any two numbers, so an insert never disturbs what is already there. Reordering becomes remove + add, which is *one* index written:

```
requested  move(C, A, W)
order      ['A', 'C', 'W', 'B']
indices    A=0.5  C=0.5625*  W=0.625  B=0.75
```

That last line is quite pleasant characteristics of fractional indexing. The `C` moved from the back to position `2` and `A`, `W`, `B` kept the indices they already had. In an array every one of them would have shifted.

In case someone is modelling fractional indexing in an RDBMS, `position` is an ordinary sortable column - `ORDER BY position` and no schema tricks. An index on `(collection, position)` serves that query directly: filter by collection, read the rows already in order. A `UNIQUE` constraint on the same pair is worth considering too, but it is a decision rather than a freebie - it turns two clients computing the same index into a constraint violation someone has to catch and retry. Ofc the DB index is not free, but since we will be inserting, updating or deleting the element at hand only, it has a potential to scale.

## "Why not integers with gaps of 1000?"

This was the objection I had to actually think about, because plenty of code ships with this approach. Positions 1000, 2000, 3000 — room to insert between them, and integers are cheap. And it works. Until someone repeatedly inserts in the same place, the gap is used up, and you need a rebalance job that renumbers the whole list. That job runs while people are editing, so it needs to lock or retry, and it is the exact O(n) write storm you adopted gaps to avoid — just deferred and now less predictable.

| action | integers & gaps | fractional index |
|---|---|---|
| normal insert | one write | one write |
| gap used up | rebalance the list | index needs more precision |
| failure mode | operational cliff | gradual growth |

Fractional swaps a cliff for a growing index. That is a good swap because the growth comes from *repeated inserts at one spot*, which real users don't do much, whereas the rebalance job hurts most exactly when the list is busiest. With floats that growth hits a hard wall, which is the next section; with strings it just costs a character.

## Competition for the real estate

I hit this writing the code. What should `add(a, c, value)` do when `b` is already sitting between `a` and `c`? The caller asked for a spot the list has moved on from - which is exactly what happens when concurrent edits happen in a natural user environment. Two people drag onto the same neighbour, and by the time the second call lands, its view of "what comes after `a`" is stale.

`right` is only an upper bound. If something already sits in the gap, the nearest one wins, and the new element lands immediately after `left`:

```python
i = bisect_right(self.chain, left.index, key=lambda el: el.index)
upper = min(right.index, self.chain[i].index) if i < len(self.chain) else right.index
```

So `add(left, right)` means *"insert somewhere strictly between these two"*. The caller anchored on `left` - after a drag, that is the element the user dropped onto - so honouring `left` is honouring the request, while `right` was only "whatever came next when I looked".

This also makes collisions impossible rather than merely unlikely. The midpoint is taken between `left` and its *immediate* occupied successor - two adjacent indices with nothing in between - so the result cannot equal an index that already exists.

## Where it breaks

I was curious how long the halving actually lasts, so I made the walkthrough insert into the same gap until it gives up. Turns out not very long:

```
51 inserts fit one gap before doubles ran out - no room left between 0.5 and 0.5000000000000001
```

51. That is one user dragging onto the same neighbour for a minute, so it is not a margin I would want to ship on.

What happens past that is the nasty part. `(left + upper) / 2.0` starts returning `left` itself, so the new element quietly gets its predecessor's index and the order is corrupt without anyone noticing. I would rather the code shout, so it raises:

```python
if not left.index < idx < upper:
    raise OverflowError(f"no room left between {left.index!r} and {upper!r}")
```

The proper fix is to stop using floats. Figma indexes with base 95 strings - the printable ASCII range - so "between" becomes a string operation that can always afford one more character. `"a"` and `"b"` are adjacent, and `"aV"` goes in between them. There is no wall to hit, and it still sorts with a plain lexicographic `ORDER BY`, so the database side does not change at all.

## What this does not solve

Everything above assumes **one authority** - one chain, one writer deciding indices. Drop that and it breaks because we are moving towards distributed consensus. Many authorities.

Here is the case that got me. Two clients go offline and both insert between the same pair, so both of them compute `0.75` - and neither is wrong, because it is the correct answer to the question they asked. The trouble starts when they sync: the two elements tie, and each client breaks that tie by whatever order the elements happened to arrive in, which is a different order on each machine. So they disagree forever, and there is no later operation that quietly repairs it.

My first idea was to catch the tie on the receiving side and nudge the incoming index a bit. That is the one thing you must not do without an authority, and it took me a while to see why: each client nudges *the other's* element, so the same element now carries a different index depending on which machine you ask. I had turned a disagreement about order into permanently inconsistent data, which is much worse.

I was sure this was a gap in Figma's post. It is not - I just had not read the drawbacks list carefully enough:

> The server can avoid ever having two objects with an identical position by just
> generating and assigning a unique position to the second insert operation.

Their answer is a server, which felt like a bit of a cheat when I was thinking about peer to peer, but honestly it is the right cheat for most products. One authority reassigns the loser once, before any client has seen the tie, so no client ever has to break one.

Without that server you need something else entirely. The order has to come out of the element *set* alone, which means indices nobody ever rewrites plus a tie-breaker living in the sort key - something like `(index, site, seq)`, where `site` is an arbitrary but *shared* way to pick a winner, so every replica picks the same one. What surprised me is that it does not matter which one wins. The edits were concurrent, both orders are equally valid, and the only thing that matters is that everyone agrees.

That is strong eventual consistency, so CRDT territory, and it drags in its own set of problems - interleaving, tombstones, identity across replicas. Out of scope here on purpose, because the single authority version is what most products actually need and it is the part worth understanding first.

## The short version

- Relative positions make reorder one write instead of N.
- Position is an ordinary sortable column; a `UNIQUE` constraint is a decision, not a freebie.
- Gaps-of-1000 trades a small cost for a rare, ugly one; fractional trades it for a small, gradual one.
- `right` is an upper bound - the nearest occupied gap wins, and the element lands after `left`.
- Floats give you ~51 inserts in a gap. Use base-N strings for real.
- Ties are only harmless when someone has the authority to break them.

## Sources

- [Figma: Realtime editing of ordered sequences](https://www.figma.com/blog/realtime-editing-of-ordered-sequences/)
- [Implementing Fractional Indexing by David Greenspan](https://observablehq.com/@dgreensp/implementing-fractional-indexing)
