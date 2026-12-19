"""Run isolated cold, concurrent, warm and restart probes against installed assets."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from fastapi.testclient import TestClient
from server.app.main import InstalledMapProvider, Settings, create_app
from tools.discovery import locate_game


def main():
    game = locate_game()
    if not game:
        raise SystemExit("Rain World not found")
    with TemporaryDirectory() as cache:
        for run in ("cold", "restart"):
            provider = InstalledMapProvider(game, Path(cache))
            with TestClient(create_app(provider, Settings(udp_port=0))) as client:
                def fetch(code):
                    start = perf_counter()
                    response = client.get(f"/api/maps/white/regions/{code}/layers/flat.svg")
                    response.raise_for_status()
                    return round((perf_counter() - start) * 1000), response.content

                with ThreadPoolExecutor(2) as pool:
                    first, second = pool.map(fetch, ["SB", "SB"])
                assert first[1] == second[1]
                print(run, "SB concurrent ms", first[0], second[0])
                for code in ("SU", "HI", "SB", "SU", "HI"):
                    print(run, code, fetch(code)[0], "ms")
                info = client.get("/api/health").json()
                print(info["event_loop"], info["flat_cache"])


if __name__ == "__main__":
    main()
