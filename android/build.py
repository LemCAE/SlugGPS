"""Build a locally signed test APK using only JDK 21 and Android SDK tools."""
from pathlib import Path
from hashlib import sha256
import os
import subprocess
import tempfile
from zipfile import ZipFile

root = Path(__file__).resolve().parents[1]
os.chdir(root)
sdk = Path(os.getenv("ANDROID_HOME") or os.getenv("ANDROID_SDK_ROOT") or "D:/AndroidSDK")
jdk = Path(os.getenv("JAVA_HOME") or "D:/JDK21") / "bin"
tools = sdk / "build-tools/36.0.0"
api = sdk / "platforms/android-35/android.jar"
cache = root / "runtime/android"
cache.mkdir(exist_ok=True, parents=True)
out = root / "runtime/dist/SlugGPS-Android-0.1.1.apk"
out.parent.mkdir(exist_ok=True)
qr = cache / "zxing.jar"
key = cache / "debug.jks"


def run(*args):
    subprocess.run(args, check=True)


def java(tool, *args):
    run(jdk / "java.exe", "-jar", tools / "lib" / (tool + ".jar"), *args)


def build(tmp):
    if not qr.exists():
        run("curl.exe", "-fsSL", "--retry", "2", "https://repo.maven.apache.org/maven2/com/google/zxing/core/3.5.3/core-3.5.3.jar", "-o", qr)
    if sha256(qr.read_bytes()).hexdigest() != "8d8064c1636fdaef7189dd9055c7d59950a8940a12f2293956446ec3c109fd82":
        raise ValueError("ZXing 3.5.3 digest mismatch")
    aapt = tools / "aapt2.exe"
    run(aapt, "compile", "--dir", "android/res", "-o", tmp / "res.zip")
    run(aapt, "link", "-I", api, "--manifest", "android/AndroidManifest.xml", "--java", tmp,
        "-o", tmp / "base.apk", tmp / "res.zip")
    run(jdk / "javac.exe", "-encoding", "UTF-8", "--release", "11", "-classpath", os.pathsep.join(map(str,[api,qr])),
        "-d", tmp, *Path("android/src").glob("*.java"), *tmp.rglob("R.java"))
    run(jdk / "java.exe", "-cp", tools / "lib/d8.jar", "com.android.tools.r8.D8", "--lib", api, "--min-api", "26", "--output", tmp, qr, *tmp.rglob("*.class"))
    with ZipFile(tmp / "base.apk", "a") as apk:
        apk.write(tmp / "classes.dex", "classes.dex")
        apk.write("android/LICENSE-ZXing.txt", "assets/LICENSE-ZXing.txt")
        apk.writestr("assets/NOTICE.txt", "ZXing Core 3.5.3, ZXing authors, Apache License 2.0. https://github.com/zxing/zxing")
    run(tools / "zipalign.exe", "4", tmp / "base.apk", tmp / "aligned.apk")
    if not key.exists():
        run(jdk / "keytool.exe", "-genkeypair", "-keystore", key, "-alias", "debug", "-storepass", "android",
            "-keypass", "android", "-keyalg", "RSA", "-validity", "10000", "-dname", "CN=SlugGPS Local Test")
    java("apksigner", "sign", "--ks", key, "--ks-pass", "pass:android", "--out", out, tmp / "aligned.apk")
    java("apksigner", "verify", "--verbose", out)
    print(out, out.stat().st_size)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=cache) as folder:
        build(Path(folder))
