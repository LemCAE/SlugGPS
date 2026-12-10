import unittest

from navigation_builder.graph import PORTAL, Edge, RoomGraph, State, search, witness
from navigation_builder.motion import CRAWL, STAND, Resources
from tests.test_navigation_collision import from_rows


class GraphTests(unittest.TestCase):
    def test_ground_pose_edges_and_directional_drop(self):
        g = from_rows(*([".................."] * 4),
                      "####..............",
                      "####..............",
                      "####..............",
                      "##################")
        graph = RoomGraph(g)
        upper = State(2, 4, STAND)
        crawl = State(2, 4, CRAWL, 1)
        self.assertIn(crawl, {e.target for e in graph.edges(upper)})
        self.assertIn(upper, {e.target for e in graph.edges(crawl)})
        self.assertFalse(graph.edges(State(9, 3, STAND)))
        candidates = [edge for edge in graph.edges(upper) if edge.target.y == 1]
        self.assertTrue(candidates, graph.diagnostics)
        drop = candidates[0]
        self.assertIsNotNone(drop.prefix)
        parents = search(graph, (drop.target,))
        self.assertNotIn((upper, 0), parents)

    def test_reciprocal_pipe_connects_separate_ground_states(self):
        geometry = from_rows("################", "#####.####.#####",
                             "#....O::::O....#", "################")
        graph = RoomGraph(geometry)
        origin = State(3, 1, CRAWL, 1)
        target = State(12, 1, CRAWL, -1)
        evidence = witness(search(graph, (origin,)), (target, 0))
        self.assertEqual([edge.action for edge in evidence],
                         ["shortcut_enter", "shortcut_transit", "shortcut_exit"])
        self.assertEqual(evidence[0].target, State(5, 1, PORTAL))

    def test_resource_consumption_and_hazard_policy(self):
        a, b, c = [State(x, 0, STAND) for x in range(3)]
        spend = Resources(1, 1, 1)

        class Chain:
            def edges(self, state):
                return {a: (Edge(a, b, "first", resources=spend),),
                        b: (Edge(b, c, "second", frozenset({(5, 4)}), spend),)}.get(state, ())

        graph = Chain()
        self.assertNotIn((c, 0), search(graph, (a,), 1, allow_hazard=True))
        self.assertNotIn((c, 0), search(graph, (a,), 2))
        parents = search(graph, (a,), 2, allow_hazard=True)
        self.assertEqual([e.action for e in witness(parents, (c, 0))], ["first", "second"])
