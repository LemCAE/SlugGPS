import argparse
import json
from pathlib import Path

from server.app.main import ROOT, InstalledDetails
from server.app.maps import InstalledMapProvider
from tools.discovery import locate_game


def main():
    parser = argparse.ArgumentParser(description="Inspect or prewarm local map layers")
    parser.add_argument("--game")
    parser.add_argument("--map", default="white", dest="map_id")
    parser.add_argument("--prewarm", nargs="+", metavar="REGION")
    args = parser.parse_args()
    config = ROOT / "runtime/config.json"
    settings = json.loads(config.read_text(encoding="utf-8-sig")) if config.is_file() else {}
    location = locate_game(args.game or settings.get("game_directory"))
    provider = InstalledMapProvider(location, ROOT / "runtime/map-cache")
    details = InstalledDetails(provider)
    if args.prewarm:
        for region in dict.fromkeys(code.upper() for code in args.prewarm):
            if not provider.files(args.map_id, region):
                parser.error(f"Unknown map/region: {args.map_id}/{region}")
            for layer in range(3):
                provider.layer_image(args.map_id, region, layer)
            for palette in ("light-walls", "dark-walls"):
                details.flat_image(args.map_id, region, palette)
            print(f"{args.map_id}/{region}: layers ready")
    files = list(provider.cache.glob("*.png"))
    size = sum(file.stat().st_size for file in files)
    print(f"Cache at {Path(provider.cache)}: {len(files)} layers, {size / 1024**2:.2f} MiB")


if __name__ == "__main__":
    main()
