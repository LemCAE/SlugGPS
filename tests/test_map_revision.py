from pathlib import Path
import tempfile
import unittest

from PIL import Image

from server.app.details import InstalledDetails
from server.app.maps import InstalledMapProvider, find_region_route, position
from server.app.protocol import Player
from tools.discovery import locate_game


def _write_region(root: Path, code: str, rect_text: str, layout_text: str, world_text: str, *,
                  subfolder: str = "world") -> None:
    d = root / "RainWorld_Data/StreamingAssets" / subfolder / code.lower()
    d.mkdir(parents=True, exist_ok=True)
    (d / "displayname.txt").write_text(code.upper(), encoding="utf8")
    (d / f"map_image_{code.lower()}.txt").write_text(rect_text, encoding="utf8")
    (d / f"map_{code.lower()}.txt").write_text(layout_text, encoding="utf8")
    (d / f"world_{code.lower()}.txt").write_text(world_text, encoding="utf8")
    Image.new("RGB", (80, 300), "#00ff00").save(d / f"map_{code.lower()}.png")


def _make_world(directory: str, regions: dict[str, tuple[str, str, str, str]]) -> InstalledMapProvider:
    root = Path(directory)
    assets = root / "RainWorld_Data/StreamingAssets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "GameVersion.txt").write_text("fixture-v1", encoding="utf8")
    for code, (rect, layout, world, sub) in regions.items():
        _write_region(root, code, rect, layout, world, subfolder=sub)
    return InstalledMapProvider(root, root / "cache")


class SyntheticGateAndMultiPipeTests(unittest.TestCase):
    def test_logical_only_gate_recovery_and_safe_resolution(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = _make_world(folder, {
                "HI": (
                    "HI_A: 5,10,12,9\n",
                    "HI_A: 0><0><0><0><0><\nConnection: HI_A,GATE_HI_GW,3,4,1,2,0,2\n",
                    "ROOMS\nHI_A : GATE_HI_GW\nGATE_HI_GW : HI_A : GATE\nEND ROOMS\n",
                    "world",
                ),
                "GW": (
                    "GW_B: 5,10,12,9\nGATE_HI_GW: 25,10,12,9\n",
                    "GW_B: 0><0><0><0><0><\nGATE_HI_GW: 0><0><0><0><0><\nConnection: GW_B,GATE_HI_GW,2,3,8,4,0,2\n",
                    "ROOMS\nGW_B : GATE_HI_GW\nGATE_HI_GW : GW_B : GATE\nEND ROOMS\n",
                    "world",
                ),
            })
            details = InstalledDetails(provider)
            hi = provider.region("white", "HI")
            gate = hi["rooms"]["GATE_HI_GW"]
            self.assertEqual(gate["geometry_status"], "logical_only")
            self.assertIsNone(gate["x"])
            self.assertIsNone(gate["layer"])

            edge = hi["connections"]["HI_A"][0]
            self.assertEqual(edge["target"], "GATE_HI_GW")
            self.assertEqual(edge["exit"], position(hi["rooms"]["HI_A"], 3 * 20 + 10, 4 * 20 + 10))
            self.assertIsNone(edge["arrival"])
            self.assertEqual(edge["gate_target_region"], "GW")

            # Room-level localization without fabricated origin/point.
            player = Player(id="p", room="GATE_HI_GW", is_local=True, x=100, y=100,
                            width_tiles=12, height_tiles=9, realized=True, in_shortcut=False)
            resolved = provider.resolve("white", "HI", player, "fixture-v1")
            self.assertEqual(resolved, {"precision": "room", "room": "GATE_HI_GW", "layer": None})
            self.assertEqual(details.room_detail("white", "HI", "GATE_HI_GW")["reason"], "missing_atlas_rect")

            # Bidirectional routing succeeds directly across the gate.
            fwd = find_region_route(provider, "white", "HI", "HI_A", "GW", "GW_B")
            rev = find_region_route(provider, "white", "GW", "GW_B", "HI", "HI_A")
            self.assertEqual(fwd["total_steps"], 3)
            self.assertEqual(fwd["transition"], {"gate": "GATE_HI_GW", "region": "GW"})
            self.assertEqual(rev["total_steps"], 3)
            self.assertEqual(rev["transition"], {"gate": "GATE_HI_GW", "region": "HI"})

    def test_gate_partner_uses_active_campaign_and_rejects_bad_candidates(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = _make_world(folder, {
                "HI": (
                    "HI_A: 5,10,12,9\nGATE_HI_SH: 25,10,12,9\nGATE_ONE_SIDED: 45,10,12,9\n",
                    "HI_A: 0><0><0><0><0><\nGATE_HI_SH: 0><0><0><0><0><\nGATE_ONE_SIDED: 0><0><0><0><0><\n",
                    "ROOMS\nHI_A : GATE_HI_SH, GATE_ONE_SIDED\nGATE_HI_SH : HI_A : GATE\nGATE_ONE_SIDED : HI_A : GATE\nEND ROOMS\n",
                    "mods/moreslugcats/world",
                ),
                # CL replaces SH in Saint's story regions.
                "CL": (
                    "CL_A: 5,10,12,9\nGATE_HI_SH: 25,10,12,9\n",
                    "CL_A: 0><0><0><0><0><\nGATE_HI_SH: 0><0><0><0><0><\n",
                    "ROOMS\nCL_A : GATE_HI_SH\nGATE_HI_SH : CL_A : GATE\nEND ROOMS\n",
                    "mods/moreslugcats/world",
                ),
                # SH is NOT in Saint's story/optional list; must not hijack GATE_HI_SH.
                "SH": (
                    "SH_A: 5,10,12,9\nGATE_HI_SH: 25,10,12,9\n",
                    "SH_A: 0><0><0><0><0><\nGATE_HI_SH: 0><0><0><0><0><\n",
                    "ROOMS\nSH_A : GATE_HI_SH\nGATE_HI_SH : SH_A : GATE\nEND ROOMS\n",
                    "world",
                ),
                # Disconnected gate room must never pair.
                "SL": (
                    "SL_A: 5,10,12,9\nGATE_ONE_SIDED: 25,10,12,9\n",
                    "SL_A: 0><0><0><0><0><\nGATE_ONE_SIDED: 0><0><0><0><0><\n",
                    "ROOMS\nSL_A : DISCONNECTED\nGATE_ONE_SIDED : DISCONNECTED : GATE\nEND ROOMS\n",
                    "world",
                ),
            })
            self.assertEqual(provider.resolve_gate_partner("downpour-saint", "HI", "GATE_HI_SH"), "CL")
            self.assertEqual(provider.resolve_gate_partner("downpour-saint", "CL", "GATE_HI_SH"), "HI")
            self.assertIsNone(provider.resolve_gate_partner("downpour-saint", "SH", "GATE_HI_SH"))
            self.assertIsNone(provider.resolve_gate_partner("downpour-saint", "HI", "GATE_ONE_SIDED"))
            route = find_region_route(provider, "downpour-saint", "HI", "GATE_HI_SH", "CL", "GATE_HI_SH")
            self.assertEqual(route["total_steps"], 1)
            with self.assertRaisesRegex(ValueError, "no_route"):
                find_region_route(provider, "downpour-saint", "HI", "GATE_HI_SH", "SH", "GATE_HI_SH")

    def test_ambiguous_multi_candidate_gate_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = _make_world(folder, {
                "HI": (
                    "HI_A: 5,10,12,9\nGATE_HI_SH: 25,10,12,9\n",
                    "HI_A: 0><0><0><0><0><\nGATE_HI_SH: 0><0><0><0><0><\n",
                    "ROOMS\nHI_A : GATE_HI_SH\nGATE_HI_SH : HI_A : GATE\nEND ROOMS\n",
                    "world",
                ),
                "CL": (
                    "CL_A: 5,10,12,9\nGATE_HI_SH: 25,10,12,9\n",
                    "CL_A: 0><0><0><0><0><\nGATE_HI_SH: 0><0><0><0><0><\n",
                    "ROOMS\nCL_A : GATE_HI_SH\nGATE_HI_SH : CL_A : GATE\nEND ROOMS\n",
                    "mods/moreslugcats/world",
                ),
                "SH": (
                    "SH_A: 5,10,12,9\nGATE_HI_SH: 25,10,12,9\n",
                    "SH_A: 0><0><0><0><0><\nGATE_HI_SH: 0><0><0><0><0><\n",
                    "ROOMS\nSH_A : GATE_HI_SH\nGATE_HI_SH : SH_A : GATE\nEND ROOMS\n",
                    "world",
                ),
            })
            # In downpour-white, CL isn't active; simulate a fixture where three active regions share a gate.
            provider._gate_index = lambda _map_id: {"GATE_HI_SH": ("CL", "HI", "SH")}
            self.assertIsNone(provider.resolve_gate_partner("downpour-white", "HI", "GATE_HI_SH"))
            self.assertTrue(provider.gate_ambiguities)


class InstalledMapRevisionTests(unittest.TestCase):
    def setUp(self):
        game = locate_game()
        if not game:
            self.skipTest("Rain World is not installed")
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.provider = InstalledMapProvider(game, Path(self.tmpdir.name))
        if self.provider.version != "v1.11.8":
            self.skipTest("Pinned to v1.11.8")

    def test_missing_gate_nodes_recovered_without_breaking_guides(self):
        gw = self.provider.region("white", "GW")
        self.assertEqual(gw["rooms"]["GATE_HI_GW"]["geometry_status"], "logical_only")
        self.assertTrue(any(e["target"] == "GATE_HI_GW" and e["exit"] is not None
                            for e in gw["connections"]["GW_B01"]))
        hi_dp = self.provider.region("downpour-white", "HI")
        self.assertEqual(hi_dp["rooms"]["GATE_HI_GW"]["geometry_status"], "logical_only")
        # Existing Wiki guide for HI downpour still applies!
        self.assertIn("flat", hi_dp["rooms"]["HI_A19"])
        self.assertEqual(hi_dp["rooms"]["HI_A19"]["flat"], [0, 652])

    def test_saint_alias_gates_are_direct_both_ways(self):
        for gate, a, b in (("GATE_HI_SH", "HI", "CL"), ("GATE_GW_SH", "GW", "CL")):
            fwd = find_region_route(self.provider, "downpour-saint", a, gate, b, gate)
            rev = find_region_route(self.provider, "downpour-saint", b, gate, a, gate)
            self.assertEqual(fwd["total_steps"], 1)
            self.assertEqual(rev["total_steps"], 1)

    def test_multi_pipe_rooms_preserve_distinct_exit_slots(self):
        rm = self.provider.region("downpour-rivulet", "RM")
        edges = [e for e in rm["connections"]["RM_LCUPSIDE"] if e["target"] == "RM_CONSTRUCT"]
        self.assertEqual(len(edges), 2)
        slots = {e["exit_slot"]: tuple(e["exit"]) for e in edges}
        self.assertEqual(slots[1], tuple(position(rm["rooms"]["RM_LCUPSIDE"], 32 * 20 + 10, 1 * 20 + 10)))
        self.assertEqual(slots[2], tuple(position(rm["rooms"]["RM_LCUPSIDE"], 35 * 20 + 10, 1 * 20 + 10)))

        wrsa = self.provider.region("watcher", "WRSA")
        if wrsa and wrsa["source"] == "installed_game":
            w_edges = [e for e in wrsa["connections"]["WRSA_WEAVER02"] if e["target"] == "WRSA_WEAVER03"]
            self.assertEqual(len(w_edges), 2)
            w_slots = {e["exit_slot"]: tuple(e["exit"]) for e in w_edges}
            self.assertEqual(w_slots[0], tuple(position(wrsa["rooms"]["WRSA_WEAVER02"], 52 * 20 + 10, 213 * 20 + 10)))
            self.assertEqual(w_slots[1], tuple(position(wrsa["rooms"]["WRSA_WEAVER02"], 21 * 20 + 10, 205 * 20 + 10)))

    def test_saint_only_sl_connection_preserved(self):
        saint_sl = self.provider.region("downpour-saint", "SL")
        self.assertTrue(any(e["target"] == "SL_C06SAINT" for e in saint_sl["connections"]["SL_A06"]))
        white_sl = self.provider.region("downpour-white", "SL")
        self.assertFalse(any(e["target"] == "SL_C06SAINT" for e in white_sl["connections"]["SL_A06"]))
