"""Read cached community cartography when no native Watcher atlas is available."""
import json
import re

SOURCE = "https://raw.githubusercontent.com/alduris/watcher-map/dc52c15a632dd2ee45b55bf717dd005ae1e9fa80/"


def valid_region(code):
    return isinstance(code, str) and re.fullmatch(r"[A-Z0-9]{2,4}", code)


class WatcherArchive:
    def __init__(self, directory):
        self.directory = directory
        index = directory / "index.json"
        self.regions = (
            {code: name for code, name in json.loads(index.read_text(encoding="utf8")).items()
             if valid_region(code) and isinstance(name, str) and (directory / f"{code}.json").is_file()}
            if index.is_file() else {}
        )

    def load(self, code):
        if code not in self.regions:
            return None
        data = json.loads((self.directory / f"{code}.json").read_text(encoding="utf8"))
        outlines = {}
        for feature in data["room_features"]:
            name = feature["properties"]["name"].upper()
            geometry = feature["geometry"]
            if name.startswith("OFFSCREENDEN_") or geometry.get("type") != "Polygon":
                continue
            points = geometry["coordinates"][0]
            xs, ys = zip(*points)
            amount = min(xs), min(ys), max(xs), max(ys)
            if amount[0] < amount[2] and amount[1] < amount[3]:
                outlines[name] = amount
        if not outlines:
            raise ValueError("Watcher preview has no room outlines")
        left = min(bounds[0] for bounds in outlines.values())
        bottom = min(bounds[1] for bounds in outlines.values())

        def point(x, y):
            return [round((y - bottom) / 20, 3), round((x - left) / 20, 3)]

        rooms = {}
        for name, (x0, y0, x1, y1) in outlines.items():
            y, x = point(x0, y0)
            rooms[name] = {"id": name, "x": x, "y": y, "width": (x1 - x0) / 20,
                           "height": (y1 - y0) / 20, "layer": 0, "poi": None}
        for feature in data.get("roomtag_features", ()):
            props = feature["properties"]
            room = rooms.get(props["room"].upper())
            tags = props.get("tags") or [props.get("tag")]
            if room:
                room["preview_tags"] = tags
                if any(tag in ("SHELTER", "ANCIENTSHELTER", "GATE") for tag in tags):
                    room["poi"] = "gate" if "GATE" in tags else "shelter"
                    room["poi_point"] = point(*feature["geometry"]["coordinates"])
        for feature in data.get("geo_features", ()):
            room = rooms.get(feature["properties"]["room"].upper())
            shape = feature["geometry"]
            if room and shape.get("type") == "MultiLineString":
                room.setdefault("preview_lines", []).extend([point(*xy) for xy in line] for line in shape["coordinates"])
        offscreen = []
        for feature in data.get("spawn_features", ()):
            props = feature["properties"]
            name = props["room"].upper()
            den = {"den": props["den"], "raw_spawns": props["spawns"]}
            if name in rooms and feature["geometry"]["type"] == "Point":
                den["point"] = point(*feature["geometry"]["coordinates"])
                rooms[name].setdefault("preview_spawns", []).append(den)
            elif name.startswith("OFFSCREENDEN_"):
                offscreen.append(den)
        links = [[point(*xy) for xy in feature["geometry"]["coordinates"]]
                 for feature in data.get("connection_features", ()) if feature["geometry"]["type"] == "LineString"]
        rifts = []
        for feature in data.get("warppoint_features", ()):
            props = feature["properties"]
            name = props["room"].upper()
            if name in rooms:
                target_region, target_room = props.get("destRegion"), props.get("destRoom")
                rifts.append({"room": name, "point": point(*feature["geometry"]["coordinates"]),
                              "target_region": target_region.upper() if target_region else None,
                              "target_room": target_room.upper() if target_room else None})
        return {"id": code, "map_id": "watcher", "name": self.regions[code], "english": self.regions[code],
                "bounds": [[0, 0], [max(room["y"] + room["height"] for room in rooms.values()),
                                    max(room["x"] + room["width"] for room in rooms.values())]],
                "source": "community_preview", "version": None, "layers": [], "rooms": rooms,
                "connections": {name: [] for name in rooms}, "preview_links": links, "rifts": rifts,
                "preview_offscreen": offscreen}
