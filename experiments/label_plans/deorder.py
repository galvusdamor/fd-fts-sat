#!/usr/bin/env python3
"""
Plan deordering on the FTS and the horizon of a deordered plan under a fixed label order.

Deordering (sound, per factor): in factor f an occurrence of label l is
  a mover   if l has a transition in f that is not a self-loop,
  a reader  if l only self-loops in f but not in every state (a precondition),
  free      otherwise (l is a no-op in f).
The movers of f keep their order, and every reader stays between the same two movers. Any
linearisation of the resulting partial order presents every factor with the same sequence of
moves and reads at the same factor states, so it is a plan iff the original is.

horizon(order, plan): the fewest R2E/sigma steps over all linearisations under a fixed order. Greedy:
per step, sweep the labels in order and fire each occurrence whose predecessors have fired (the
earliest pending occurrence of a label first, at most once per label and step). Firing early only
enables, so the greedy sweep is optimal.
"""
import collections


def deorder(fts, plan):
    """predecessor lists: preds[i] = occurrences that must come before occurrence i"""
    preds = [set() for _ in plan]
    movers_cache = {}
    def kind(f, l):
        k = (f, l)
        if k not in movers_cache:
            tr = fts.trans[f].get(l)
            if not tr:
                movers_cache[k] = 0
            elif any(s != t for s, t in tr):
                movers_cache[k] = 2
            elif len({s for s, _ in tr}) < fts.size[f]:
                movers_cache[k] = 1
            else:
                movers_cache[k] = 0
        return movers_cache[k]
    relevant = collections.defaultdict(list)
    for f in range(fts.F):
        for l in fts.trans[f]:
            relevant[l].append(f)
    last_mover = {}              # f -> occurrence
    readers_since = collections.defaultdict(list)   # f -> readers after the last mover
    for i, l in enumerate(plan):
        for f in relevant.get(l, ()):
            k = kind(f, l)
            if k == 0:
                continue
            if f in last_mover:
                preds[i].add(last_mover[f])
            if k == 2:
                preds[i].update(readers_since[f])
                last_mover[f] = i
                readers_since[f] = []
            else:
                readers_since[f].append(i)
    # the same label: occurrences keep their order (a label fires at most once per step anyway)
    last = {}
    for i, l in enumerate(plan):
        if l in last:
            preds[i].add(last[l])
        last[l] = i
    return preds


def horizon(order, plan, preds):
    pos = {l: i for i, l in enumerate(order)}
    succ = [[] for _ in plan]
    missing = [len(p) for p in preds]
    for i, p in enumerate(preds):
        for j in p:
            succ[j].append(i)
    # ready occurrences per label: the earliest pending occurrence is the only candidate of its label
    pending = collections.defaultdict(collections.deque)
    for i, l in enumerate(plan):
        pending[l].append(i)
    done, steps = 0, 0
    labels = sorted(pending, key=pos.get)
    while done < len(plan):
        steps += 1
        fired = 0
        for l in labels:                         # one sweep in label order
            q = pending[l]
            if q and missing[q[0]] == 0:
                i = q.popleft()
                done += 1; fired += 1
                for j in succ[i]:
                    missing[j] -= 1
        if fired == 0:
            raise ValueError("cyclic precedence")
    return steps


def horizon_dup(order, plan, preds):
    """horizon() for an order in which a label may occur several times: one sweep per step over the
    positions of the order; at each position the earliest pending, ready occurrence of its label
    fires (so a label fires at most as often per step as it occurs in the order). Labels of the plan
    missing from the order are appended."""
    succ = [[] for _ in plan]
    missing = [len(p) for p in preds]
    for i, p in enumerate(preds):
        for j in p:
            succ[j].append(i)
    pending = collections.defaultdict(collections.deque)
    for i, l in enumerate(plan):
        pending[l].append(i)
    seen = set(order)
    order = list(order) + [l for l in dict.fromkeys(plan) if l not in seen]
    done, steps = 0, 0
    while done < len(plan):
        steps += 1
        fired = 0
        for l in order:
            q = pending.get(l)
            if q and missing[q[0]] == 0:
                i = q.popleft()
                done += 1; fired += 1
                for j in succ[i]:
                    missing[j] -= 1
        if fired == 0:
            raise ValueError("cyclic precedence")
    return steps
