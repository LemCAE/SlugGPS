"""Generate an explicit browser-test atlas from the tracked offline terrain snapshot."""

from PIL import Image

from navigation_builder.dataset import Dataset, tiles

# Test layout in atlas pixels, independent of the installed game's atlas artwork.
LAYOUTS = {
    "SU": {
        "SU_A20": (136, 84, 1), "SU_A29": (76, 77, 1), "SU_A33": (202, 48, 1),
        "SU_A34": (204, 101, 0), "SU_A35": (74, 121, 1), "SU_B09": (55, 159, 1),
        "SU_B13": (264, 21, 1), "GATE_SU_HI": (327, 26, 2), "SU_B04": (264, 103, 1),
        "SU_A22": (132, 164, 0), "SU_A23": (192, 179, 1), "SU_S01": (94, 222, 1),
    },
    "HI": {
        "GATE_SU_HI": (24, 90, 1), "HI_B04": (85, 78, 1), "HI_S03": (78, 161, 1),
        "HI_A07": (152, 90, 2), "HI_B12": (80, 0, 0),
        "HI_C04": (225, 0, 1), "HI_A21": (291, 95, 1), "HI_S02": (285, 160, 1),
    },
}


def build_snapshot_fixture(snapshot, root):
    dataset = Dataset(snapshot)
    assets = root / "RainWorld_Data/StreamingAssets"
    world = assets / "world"
    world.mkdir(parents=True)
    (assets / "GameVersion.txt").write_text("browser-fixture", encoding="utf-8")
    for code, layout in LAYOUTS.items():
        folder = world / code.lower()
        folder.mkdir()
        slug = code.lower()
        rooms = {name: dataset.room(f"white/{code}/{name}") for name in layout}
        width = max(x + rooms[key].terrain["width"] for key, (x, _, _) in layout.items()) + 14
        height = max(y + rooms[key].terrain["height"] for key, (_, y, _) in layout.items()) + 14
        image = Image.new("RGB", (width, height * 3), (0, 255, 0))
        placements, world_rows, map_rows = [], [], []
        for name, room in rooms.items():
            terrain = room.terrain
            w, h = terrain["width"], terrain["height"]
            x, y, depth = layout[name]
            top = (depth + 1) * height - y - h
            placements.append(f"{name}: {x},{y + depth * height},{w},{h}")
            map_rows.append(f"{name}: 0><0><{x * 2}><{y * 2}><{depth}><")
            for (tx, ty), tile in tiles(terrain).items():
                color = (255, 0, 0) if tile.terrain == 1 else (0, 0, 0)
                if tile.terrain == 0 and 6 in tile.flags:
                    color = (0, 0, 255)
                image.putpixel((x + tx, top + h - 1 - ty), color)
            links = room.instance["links"]
            targets = [link["declared"] if link["declared"] in rooms else "DISCONNECTED" for link in links]
            world_rows.append(" : ".join((name, ", ".join(targets), *room.instance["tags"])))
            for link in links:
                target = link["declared"]
                if target not in rooms or len(link["entrances"]) != 1:
                    continue
                reverse = next((row for row in rooms[target].instance["links"]
                                if row["declared"] == name and len(row["entrances"]) == 1), None)
                if reverse:
                    sx, sy = link["entrances"][0]
                    tx, ty = reverse["entrances"][0]
                    map_rows.append(f"Connection: {name},{target},{sx},{sy},{tx},{ty},0,2")
            path = assets / room.instance["room_asset"]
            path.parent.mkdir(parents=True, exist_ok=True)
            codes = [",".join(map(str, terrain["palette"][i])) for i in terrain["cells"]]
            header = f"{w}*{h}|{room.room_asset['water_level_tile']}|0"
            path.write_text("\n".join((name, header, *([""] * 9), "|".join(codes) + "|")), encoding="utf-8")
        world_source = dataset.manifest["worlds"][f"white/{code}"]
        creature_rows = [row for row in world_source["creature_lines"]
                         if any(name in row for name in rooms)]
        (folder / f"world_{slug}.txt").write_text(
            "\n".join(("ROOMS", *world_rows, "END ROOMS", "CREATURES", *creature_rows, "END CREATURES")), encoding="utf-8")
        (folder / f"map_{slug}.txt").write_text("\n".join(map_rows), encoding="utf-8")
        (folder / f"map_image_{slug}.txt").write_text("\n".join(placements), encoding="utf-8")
        (folder / "displayname.txt").write_text({"SU": "Outskirts", "HI": "Industrial Complex"}[code], encoding="utf-8")
        image.save(folder / f"map_{slug}.png")
