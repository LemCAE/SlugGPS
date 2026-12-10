"""Cache the Downpour map's original-style symbols for same-origin offline use."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from PIL import Image
from server.app.watcher import SOURCE as WATCHER_SOURCE

SOURCE = "https://rain-world-downpour-map.github.io/"
ROOT = Path(__file__).resolve().parents[1]
ICON_NAME = re.compile(r"[\w-]{1,80}", re.ASCII)
ENTRY = re.compile(r'^\s*"([^"]+)"\s*:\s*"([A-Za-z0-9_-]+)"', re.MULTILINE)
TABLES = {
    "symbols": "icon_by_name",
    "objects": "standard_placed_object_icons",
    "mechanical": "mechanical_placed_object_icons",
    "decorative": "decorative_placed_object_icons",
}
ROOM_SYMBOLS = {
    "shelter": "Shelter_icon", "ancient_shelter": "AncientShelter_icon", "gate": "Gate_icon",
    "swarm": "SwarmRoom_icon", "toll": "ScavOutpost_icon", "merchant": "ScavTrader_icon",
}
WATCHER_CREATURES = ("BasiliskLizard", "BigMoth", "BlizzardLizard", "DrillCrab", "Frog", "IndigoLizard", "MothGrub",
                     "PeachLizard", "Rat", "Rattler", "ScavengerDisciple", "ScavengerTemplar", "SmallMoth", "ZoopLizard")
WATCHER_ICONS = {f"Watcher_{name}": f"resources/icons/{name.lower()}.png" for name in WATCHER_CREATURES}
WATCHER_ICONS.update(Watcher_portrait="resources/slugcats/watcher.png", Watcher_rift="resources/warp/unknown.png")


def fetch(path, limit, source=SOURCE):
    with urlopen(source + path, timeout=12) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Unexpectedly large map resource: {path}")
    return data


def import_symbols(cache):
    script = fetch("global.js", 120_000)
    tables = {}
    for category, name in TABLES.items():
        match = re.search(r"const " + name + r"\s*=\s*\{(.*?)^\}", script.decode("utf-8-sig"), re.M | re.S)
        if not match:
            raise ValueError(f"Upstream symbol mapping missing: {name}")
        tables[category] = dict(ENTRY.findall(match[1]))
    tables["room_tags"] = ROOM_SYMBOLS
    tables["symbols"].update({name: f"Watcher_{name}" for name in WATCHER_CREATURES})
    tables["symbols"].update(watcher="Watcher_portrait", WatcherRift="Watcher_rift")
    required = set().union(*(mapping.values() for mapping in tables.values()))
    required = {name for name in required if ICON_NAME.fullmatch(name)}
    cache.mkdir(parents=True, exist_ok=True)

    def import_one(name):
        file = cache / (name + ".png")
        try:
            if file.is_file():
                data = file.read_bytes()
            elif name in WATCHER_ICONS:
                data = fetch(WATCHER_ICONS[name], 120_000, WATCHER_SOURCE)
            else:
                data = fetch(f"resources/icons/{name}.png", 120_000)
            with Image.open(BytesIO(data)) as image:
                if image.format != "PNG" or max(image.size) > 512:
                    raise ValueError("Unexpected icon format or dimensions")
                rgba = image.convert("RGBA")
                box = rgba.getchannel("A").getbbox()
                if not box:
                    box = (0, 0, *rgba.size)
                rgba.crop(box).save(cache / "display" / file.name, optimize=True)
            if not file.is_file():
                file.write_bytes(data)
            return name, sha256(data).hexdigest(), None
        except (OSError, ValueError, HTTPError, URLError) as error:
            return name, None, str(error)

    (cache / "display").mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(import_one, sorted(required)))
    available = {name: digest for name, digest, error in results if digest}
    if not available:
        raise ValueError("No usable Downpour map symbol images were returned")
    metadata = {
        "source": SOURCE,
        "watcher_source": WATCHER_SOURCE,
        "source_metadata_sha256": sha256(script).hexdigest(),
        "files": available,
        **{group: {key: name for key, name in icons.items() if name in available}
           for group, icons in tables.items()},
    }
    pending = cache / "manifest.tmp"
    pending.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(cache / "manifest.json")
    failures = [(name, error) for name, _, error in results if error]
    print(f"{len(available)} symbols cached at {cache}")
    if failures:
        print(f"{len(failures)} optional symbols unavailable: " + ", ".join(name for name, _ in failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "runtime/map-symbols")
    args = parser.parse_args()
    try:
        import_symbols(args.cache)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Symbol import failed: {error}\n")
