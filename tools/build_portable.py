"""Build a Windows x64 distribution from a release Mod build and the project venv."""
from hashlib import sha256
from importlib.metadata import distribution
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

PYTHON = "python-3.14.5-embed-amd64.zip"
DIGEST = "ba6bd811c4eedb19195cf275770ef127e893d63701e24152606e2cb76f6d876a"
PACKAGES = """fastapi uvicorn websockets pillow qrcode starlette pydantic pydantic_core
typing_extensions typing-inspection annotated-doc annotated-types anyio click colorama h11
idna opentelemetry-api""".split()


def main():
    if sys.version_info[:2] != (3, 14) or sys.platform != "win32":
        raise SystemExit("Use the 64-bit Windows Python 3.14 project environment")
    source = Path("runtime") / PYTHON
    if not source.exists() or sha256(source.read_bytes()).hexdigest() != DIGEST:
        raise SystemExit(f"Download https://www.python.org/ftp/python/3.14.5/{PYTHON} to {source} and verify SHA256 {DIGEST}")
    dist = Path("runtime/dist")
    version = json.loads((dist / "sluggps/modinfo.json").read_text(encoding="utf8"))["version"]
    target = dist / f"SlugGPS-Windows-x64-{version}.zip"
    runtime = ".venv/Scripts/"
    with ZipFile(target, "w", ZIP_DEFLATED) as bundle:
        with ZipFile(source) as embedded:
            for name in embedded.namelist():
                if name != "python314._pth":
                    bundle.writestr(runtime + name, embedded.read(name))
        bundle.writestr(runtime + "python314._pth", "python314.zip\n.\n../Lib/site-packages\n../../.\n")
        for package in PACKAGES:
            dep = distribution(package)
            for file in dep.files:
                if ".." not in file.parts and file.suffix != ".pyc" and file.name != "direct_url.json":
                    bundle.write(dep.locate_file(file), ".venv/Lib/site-packages/" + file.as_posix())
        for pattern in ("server/*.py", "server/app/*.py", "server/app/flat_guides_data.json",
                        "navigation_builder/*.py", "tools/discovery.py",
                        "tools/simulator.py", "tools/import_map_symbols.py", "web/index.html", "web/src/*.js", "web/styles/*.css",
                        "web/vendor/leaflet/**/*", "scripts/common.ps1", "scripts/install_mod.ps1",
                        "scripts/uninstall_mod.ps1", "runtime/dist/sluggps/plugins/SlugGPS.dll",
                        "runtime/dist/sluggps/modinfo.json"):
            files = [path for path in Path().glob(pattern) if path.is_file()]
            if not files and pattern != "server/*.py":
                raise FileNotFoundError(pattern)
            for path in files:
                bundle.write(path)
        for action in ("install", "uninstall"):
            bundle.writestr(action + ".cmd", '@echo off\r\ncd /d "%~dp0"\r\n'
                            f'powershell -NoProfile -ExecutionPolicy Bypass -File scripts/{action}_mod.ps1 %*\r\npause\r\n')
        bundle.writestr("使用说明.txt", ("关闭雨世界，解压到可长期保留、可写的文件夹。双击 install.cmd，"
            "在 Remix 启用 SlugGPS，保存自动启动和局域网设置后重启游戏。无需另外安装 Python。"
            "不要删除解压目录。升级前关闭服务和游戏，解压新版后运行新版 install.cmd。"
            "换目录时自行迁移 runtime/config.json。卸载时关闭游戏并运行 uninstall.cmd。"
            "游戏地图由本机读取，首次安装联网准备图标，社区预览缓存未打包。").encode("utf-8-sig"))
    print(target, target.stat().st_size)


if __name__ == "__main__":
    main()
