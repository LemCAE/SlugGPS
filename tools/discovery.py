import ctypes
import os
import re
from pathlib import Path

APP_ID = "312520"
ASSETS = Path("RainWorld_Data/StreamingAssets")


def steam_roots():
    if os.name != "nt":
        return
    import winreg

    for hive, key, name in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(hive, key) as handle:
                yield Path(winreg.QueryValueEx(handle, name)[0])
        except OSError:
            continue
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for index in range(26):
        if mask & (1 << index):
            drive = Path(f"{chr(65 + index)}:/")
            for directory in ("Steam", "SteamLibrary", "Program Files (x86)/Steam", "Program Files/Steam",
                              "Games/Steam", "Games/SteamLibrary"):
                yield drive / directory


def locate_game(override=None):
    override = override or os.environ.get("SLUGGPS_GAME")
    if override:
        game = Path(override).expanduser()
        if (game / ASSETS / "world").is_dir():
            return game.resolve()
        raise ValueError(f"Rain World StreamingAssets not found in {game}")
    for steam in dict.fromkeys(steam_roots()):
        folders = steam / "steamapps" / "libraryfolders.vdf"
        libraries = [steam]
        if folders.is_file():
            paths = re.findall(r'"path"\s+"([^"]+)"', folders.read_text(encoding="utf-8-sig"))
            libraries.extend(Path(path.replace("\\\\", "\\")) for path in paths)
        for library in dict.fromkeys(libraries):
            manifest = library / "steamapps" / f"appmanifest_{APP_ID}.acf"
            if not manifest.is_file():
                continue
            match = re.search(r'"installdir"\s+"([^"]+)"', manifest.read_text(encoding="utf-8-sig"))
            if match:
                game = library / "steamapps" / "common" / match[1]
                if (game / ASSETS / "world").is_dir():
                    return game.resolve()
    return None


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Find the Rain World Steam installation")
    parser.add_argument("--game")
    args = parser.parse_args()
    game = locate_game(args.game)
    if game:
        print(game)
    else:
        parser.exit(1, "Rain World not found. Specify the game directory with --game.\n")
