import argparse
from hashlib import sha256
import json
from pathlib import Path
import socket
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
import os

from tools.discovery import ASSETS, locate_game


def _file_sha256(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description="Check local SlugGPS dependencies and connections")
    parser.add_argument("--game")
    parser.add_argument("--port", type=int)
    parser.add_argument("--address", default="127.0.0.1")
    args = parser.parse_args()
    settings = Path("runtime/config.json")
    config = json.loads(settings.read_text(encoding="utf-8-sig")) if settings.is_file() else {}
    game = locate_game(args.game or config.get("game_directory"))
    port = args.port or config.get("http_port", 8765)
    udp_port = config.get("udp_port", 8766)
    print("Game:", game or "not found")
    if game:
        assets = game / ASSETS
        for name in ("GameVersion.txt", "enabledMods.txt"):
            path = assets / name
            if path.is_file():
                values = path.read_text(encoding="utf-8-sig").splitlines()
                if name == "enabledMods.txt":
                    values = [Path(value.removeprefix("[WORKSHOP]")).name for value in values]
                print(name + ":", ", ".join(values) or "(empty)")
        for relative in ("RainWorld_Data/Managed/Assembly-CSharp.dll", "BepInEx/core/BepInEx.dll",
                         "BepInEx/plugins/HOOKS-Assembly-CSharp.dll", ASSETS / "world/su/map_su.png"):
            print(str(relative) + ":", "found" if (game / relative).is_file() else "missing")
        installed_dll = game / ASSETS / "mods/sluggps/plugins/SlugGPS.dll"
        dist_dll = Path("runtime/dist/sluggps/plugins/SlugGPS.dll")
        if not installed_dll.is_file():
            print(str(ASSETS / "mods/sluggps/plugins/SlugGPS.dll") + ": missing (run scripts/install_mod.ps1)")
        elif dist_dll.is_file() and _file_sha256(installed_dll) != _file_sha256(dist_dll):
            print(str(ASSETS / "mods/sluggps/plugins/SlugGPS.dll") + ": outdated (run scripts/install_mod.ps1 to update)")
        else:
            print(str(ASSETS / "mods/sluggps/plugins/SlugGPS.dll") + ": found (up to date)")
    cache = Path("runtime/map-cache")
    print("Cached map layers:", sum(1 for _ in cache.glob("*.png")))
    token = os.getenv("SLUGGPS_TOKEN") or config.get("access_token")
    request = Request(f"http://{args.address}:{port}/api/health",
                      headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=2) as response:
            print("Service:", response.read().decode())
    except (HTTPError, URLError, TimeoutError) as exc:
        print("Service:", exc)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                udp.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                udp.bind(("127.0.0.1", udp_port))
                print(f"UDP 127.0.0.1:{udp_port} available")
            except OSError as error:
                print(f"UDP 127.0.0.1:{udp_port}:", error)


if __name__ == "__main__":
    main()
