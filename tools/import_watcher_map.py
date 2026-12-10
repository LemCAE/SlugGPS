"""Cache Watcher community map metadata for offline preview. No image tiles."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from server.app.watcher import SOURCE, valid_region

ROOT = Path(__file__).resolve().parents[1]
KEEP = ("room_features", "roomtag_features", "connection_features", "geo_features", "spawn_features", "warppoint_features")


def download(relative, limit):
    with urlopen(SOURCE + relative, timeout=20) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Unexpectedly large resource: {relative}")
    return json.loads(data)


def save(path, data):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(data, stream, ensure_ascii=False, separators=(",", ":"))
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def import_maps(cache, region_codes):
    index = download("regions.json", 200_000)
    regions = {code: entry["name"] for code, entry in index.items()
               if valid_region(code) and "watcher" in entry.get("slugcats", ())}
    selected = list(dict.fromkeys(region_codes or regions))
    if missing := set(selected) - set(regions):
        raise ValueError("Unknown upstream regions: " + ", ".join(sorted(missing)))
    cache.mkdir(exist_ok=True, parents=True)
    save(cache / "index.json", regions)

    def import_one(code):
        target = cache / f"{code}.json"
        if target.is_file() and "spawn_features" in json.loads(target.read_text(encoding="utf-8")):
            return code
        payload = download(f"slugcats/{code}/Watcher/region.json", 12_000_000)
        if not isinstance(payload.get("room_features"), list) or not payload["room_features"]:
            raise ValueError(f"{code}: No upstream room features")
        compact = {key: payload.get(key, []) for key in KEEP}
        save(target, compact)
        return code

    failures = []
    with ThreadPoolExecutor(max_workers=6) as executor:
        pending = {code: executor.submit(import_one, code) for code in selected}
        for code, job in pending.items():
            try:
                print(f"{job.result()} ready", flush=True)
            except (OSError, ValueError) as error:
                failures.append(f"{code}: {error}")
    count = sum((cache / f"{code}.json").is_file() for code in regions)
    print(f"{count}/{len(regions)} Watcher region previews cached")
    if failures:
        raise ValueError("\n".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("regions", nargs="*", type=str.upper, metavar="REGION")
    parser.add_argument("--cache", type=Path, default=ROOT / "runtime/watcher-preview")
    args = parser.parse_args()
    try:
        import_maps(args.cache, args.regions)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Watcher import failed: {error}\n")
