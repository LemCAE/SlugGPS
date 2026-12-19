"""Cache the Downpour map's original-style symbols for same-origin offline use."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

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
WATCHER_CREATURES = ("TowerCrab", "BigSandGrub", "FireSprite", "FireSpriteLarva", "Hoverfly",
                     "BasiliskLizard", "BigMoth", "BlizzardLizard", "DrillCrab", "Frog", "IndigoLizard", "MothGrub",
                     "PeachLizard", "Rat", "Rattler", "ScavengerDisciple", "ScavengerTemplar", "SmallMoth", "ZoopLizard")
WATCHER_ICONS = {f"Watcher_{name}": f"resources/icons/{name.lower()}.png" for name in WATCHER_CREATURES}
WATCHER_ICONS.update(Watcher_portrait="resources/slugcats/watcher.png", Watcher_rift="resources/warp/unknown.png")


# Official Rain World Wiki, Creatures page. Cache locally like the map sprites.
WIKI_SOURCE = "https://static.wikitide.net/rainworldwiki/"
WIKI_PATHS = {
    "Angler": "0/06/Angler_icon.png", "Barnacle": "0/07/Barnacle_icon.png",
    "Loach": "1/11/Loach_icon.png", "SkyWhale": "1/1e/Sky_Whale_icon.png",
    "RotLoach": "c/cc/Rot_Behemoth_icon.png", "Tardigrade": "e/ef/Tardigrade_icon.png",
    "TempleGuard": "c/cc/Guardian_icon.png", "GarbageWorm": "5/56/Garbage_Worm_icon.png",
    "VultureGrub": "3/3b/Vulture_Grub_icon.png", "Hazer": "3/32/Hazer_icon.png",
    "StowawayBug": "e/e8/Stowaway_icon.png", "BigJelly": "2/21/Giant_Jellyfish_icon.png",
    "JellyFish": "b/b0/Jellyfish_icon.png", "BoxWorm": "4/4c/Box_Worm_icon.png",
    "SandGrub": "6/62/Sand_Grub_icon.png", "AltSkyWhale": "4/40/Locust_Whale_icon.png",
}
WIKI_ICONS = {"Wiki_" + key: path for key, path in WIKI_PATHS.items()}
TOKEN_ICONS = {kind: "Watcher_" + kind for kind in
               ("BlueToken", "GreenToken", "RedToken", "GoldToken", "DevToken")}
WATCHER_ICONS.update({name: f"resources/icons/{key.lower()}.png" for key, name in TOKEN_ICONS.items()})


WIKI_TOKENS = {
    "BlueToken": "e/ee/Sandbox", "GreenToken": "7/78/Slugcat", "GoldToken": "8/8d/Arena",
    "RedToken": "0/06/Safari", "WhiteToken": "3/3a/Broadcast",
}
WIKI_ICONS.update({"Wiki_" + key: path + "_unlock_found_%28large%29.png" for key, path in WIKI_TOKENS.items()})


def fetch(path, limit, source=SOURCE):
    request = Request(source + path, headers={"User-Agent": "SlugGPS/1.0 (Rain World map symbol cache)"})
    with urlopen(request, timeout=12) as response:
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
    tables["symbols"].update({key: "Wiki_" + key for key in WIKI_PATHS})
    tables["objects"].update(TOKEN_ICONS)
    required = {"Wiki_" + key for key in WIKI_TOKENS} | set().union(*(mapping.values() for mapping in tables.values()))
    required = {name for name in required if ICON_NAME.fullmatch(name)}
    cache.mkdir(parents=True, exist_ok=True)

    def import_one(name):
        file = cache / (name + ".png")
        try:
            if file.is_file():
                data = file.read_bytes()
            elif name in WIKI_ICONS:
                data = fetch(WIKI_ICONS[name], 120_000, WIKI_SOURCE)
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
    for kind in WIKI_TOKENS:
        if "Wiki_" + kind in available:
            tables["objects"][kind] = "Wiki_" + kind
    metadata = {
        "source": SOURCE,
        "watcher_source": WATCHER_SOURCE,
        "wiki_source": WIKI_SOURCE,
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
