"""Audit the installed map against the Downpour site's actual source datasets."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from urllib.request import urlopen

from server.app.details import InstalledDetails
from server.app.maps import InstalledMapProvider
from tools.discovery import locate_game

ROOT = "https://raw.githubusercontent.com/NobleCat57/vanilla-1.9.07b/v1.9.07b/"
SAMPLES = {
    ("white", "SU"): "noble-su.json",
    ("white", "HI"): "noble-hi.json",
    ("yellow", "SU"): "noble-yellow-su.json",
}


def upstream(cache, campaign, region):
    filename = cache / SAMPLES[campaign, region]
    url = ROOT + f"{campaign}/{region.lower()}/region.json"
    if not filename.is_file():
        with urlopen(url, timeout=20) as response:
            filename.write_bytes(response.read())
    data = filename.read_bytes()
    return json.loads(data), {"url": url, "sha256": sha256(data).hexdigest()}


def upstream_origin(data, room):
    known = []
    for feature in data["tilenode_features"]:
        if feature["properties"]["roomname"] == room:
            tile = feature["properties"]["roomtile"]
            x, y = feature["geometry"]["coordinates"]
            known.append((x - 20 * tile["coordX"] - 10, y - 20 * tile["coordY"] - 10))
    return tuple(median(axis) for axis in zip(*known)) if known else None


def to_tile(point, origin):
    return tuple(round((coord - base - 10) / 20) for coord, base in zip(point, origin))


def entries_to_signature(entries, imported):
    stamps = []
    for entry in entries:
        if imported and entry["is_lineage"]:
            stamps.append((tuple(entry["lineage"]), tuple(map(float, entry["lineage_probs"]))))
        elif not imported and "lineage" in entry:
            stages = entry["lineage"]
            stamps.append((tuple(step["creature"] for step in stages), tuple(step["chance"] for step in stages)))
        else:
            stamps.append((entry["creature"], entry["amount"] if imported else entry["count"]))
    return Counter(stamps)


def compare(provider, map_id, region, external, origins):
    output = {"map_id": map_id, "region": region, "same_config": 0, "different_config": [],
              "missing_native": [], "same_tile": 0, "different_tile": [], "offscreen": []}
    region_data = provider.maps.region(map_id, region)
    for feature in external["creatures_features"]:
        props = feature["properties"]
        name, index = props["room"], props["den"]
        if name == "OFFSCREEN":
            output["offscreen"].append(index)
            continue
        if name not in region_data["rooms"]:
            output["missing_native"].append([name, index])
            continue
        room = provider.room_detail(map_id, region, name)
        spawn = next((entry for entry in room.get("spawns", []) if entry["den"] == index), None)
        if spawn is None:
            output["missing_native"].append([name, index])
            continue
        a = entries_to_signature(props["creatures"], True)
        b = entries_to_signature(spawn["entries"], False)
        if a == b:
            output["same_config"] += 1
        else:
            output["different_config"].append({"room": name, "den": index,
                                               "upstream": list(a.elements()), "installed": list(b.elements())})
        origin_source = external if any(f["properties"]["roomname"] == name for f in external["tilenode_features"]) else origins
        origin = upstream_origin(origin_source, name)
        if origin:
            tile = to_tile(feature["geometry"]["coordinates"], origin)
            if tile == spawn["tile"]:
                output["same_tile"] += 1
            else:
                output["different_tile"].append({"room": name, "den": index, "upstream": tile,
                                                 "installed": spawn["tile"]})
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("runtime/research/phase2"))
    parser.add_argument("--output", type=Path, default=Path("runtime/evidence/phase2-upstream.json"))
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    provider = InstalledDetails(InstalledMapProvider(locate_game(), Path("runtime/map-cache")))
    results = {"native_version": provider.maps.version, "campaigns": [], "original_layout": [], "exit_checks": []}
    origin = {}
    for campaign, region in SAMPLES:
        external, source = upstream(args.cache, campaign, region)
        if campaign == "white":
            origin[region] = external
        results["campaigns"].append({**source, **compare(provider, f"downpour-{campaign}", region, external, origin[region])})
        results["original_layout"].append({**source, **compare(provider, campaign, region, external, origin[region])})
    for region, name in (("SU", "SU_A22"), ("HI", "HI_B04")):
        data = origin[region]
        ref = upstream_origin(data, name)
        ends = {tuple(feature["geometry"]["coordinates"][index]) for feature in data["connection_features"] for index in (0, -1)}
        for node in provider.room_detail("white", region, name)["markers"]:
            if node["kind"] != "exit":
                continue
            upstream_endpoint = tuple(round(base + tile * 20 + 10) for base, tile in zip(ref, node["tile"]))
            results["exit_checks"].append({"region": region, "room": name, "tile": node["tile"],
                                           "target": node["target"]["room"],
                                           "matched": upstream_endpoint in ends})
    data = origin["HI"]
    hi = provider.maps.region("downpour-white", "HI")
    endpoints = {tuple(feature["geometry"]["coordinates"][index])
                 for feature in data["connection_features"] for index in (0, -1)}
    results["industrial_route"] = []
    for name, target in (("HI_C04", "HI_A21"), ("HI_A21", "HI_C04"),
                         ("HI_A21", "HI_S02"), ("HI_S02", "HI_A21")):
        room = hi["rooms"][name]
        node = next(node for node in provider.room_detail("downpour-white", "HI", name)["markers"]
                    if node["kind"] == "exit" and node["target"] and node["target"]["room"] == target)
        edge = next(edge for edge in hi["connections"][name] if edge["target"] == target)
        ref = upstream_origin(data, name)
        upstream_point = tuple(round(base + tile * 20 + 10) for base, tile in zip(ref, node["tile"]))
        results["industrial_route"].append({"room": name, "target": target, "tile": node["tile"],
                                            "flat": [room["flat"][0] + node["tile"][1] + .5,
                                                     room["flat"][1] + node["tile"][0] + .5],
                                            "matched": edge["exit"] == node["point"] and upstream_point in endpoints})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name in ("campaigns", "original_layout"):
        for group in results[name]:
            print(name, group["map_id"], group["region"], "spawn configs matched", group["same_config"],
                  "different", len(group["different_config"]), "upstream-only", len(group["missing_native"]),
                  "den tiles matched", group["same_tile"], "different", len(group["different_tile"]))
    print("Upstream exit anchors matched", sum(item["matched"] for item in results["exit_checks"]), "/", len(results["exit_checks"]))
    print("Industrial route anchors matched", sum(item["matched"] for item in results["industrial_route"]), "/ 4")
    if provider.maps.version == "v1.11.8":
        expected = [38, 29, 33]
        assert [group["same_config"] for group in results["campaigns"]] == expected
        assert all(group["same_tile"] == count for group, count in zip(results["campaigns"], expected))
        assert len(results["exit_checks"]) == 7 and all(item["matched"] for item in results["exit_checks"])
        assert all(item["matched"] for item in results["industrial_route"])


if __name__ == "__main__":
    main()
