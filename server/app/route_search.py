"""Shared stable Dijkstra traversal for the map and evidence-based routes."""

from heapq import heappop, heappush
from itertools import count
from math import isfinite


def shortest_path(initial, is_goal, expand):
    """Return the goal and its predecessor map, with input order breaking exact ties."""
    order = count()
    pending = [(0, 0, next(order), initial)]
    distances = {initial: (0, 0)}
    before = {initial: None}
    while pending:
        cost, hops, _, node = heappop(pending)
        if distances[node] != (cost, hops):
            continue
        if is_goal(node):
            return node, before
        for step, weight, evidence in expand(node):
            total = cost + weight
            if weight < 0 or not isfinite(total):
                raise ValueError("invalid_route_cost")
            candidate = total, hops + 1
            if step not in distances or candidate < distances[step]:
                distances[step] = candidate
                before[step] = node, evidence
                heappush(pending, (*candidate, next(order), step))
    return None, before
