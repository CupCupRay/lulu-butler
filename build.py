"""Build portable releases with explicit application files and pinned Windows dependencies."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
WIN = ROOT / "windows"
COMMON = [
    "agents.py",
    "controls.py",
    "monitor.py",
    "view.py",
    "live.py",
    "companion.py",
]
MEDIA = ["media/sleep.png"] + [
    f"media/{key}-{width}.webp"
    for key in ("work", "idle", "input", "drink", "ask", "done", "error")
    for width in (288, 576)
]
PACKAGES = {
    "https://www.python.org/ftp/python/3.13.12/python-3.13.12-embed-amd64.zip": "76f238f606250c87c6beac75dccd35ee99070a13490555936abb6cb64ecce3d0",
    "https://files.pythonhosted.org/packages/d5/d2/cc4dc1271e464942db7ee278baae2daa99ee77cb2af744025c04da585a3e/websocket_client-1.9.2-py3-none-any.whl": "e1a673830a9c7bfa47b1cd3d5e4178f4c9651d80a4eab02c9c23a1c3ec6250ce",
    "https://files.pythonhosted.org/packages/d7/ed/1b16fb66a37e1b9e41370b93b2c614c7da761a5b2a41dc333f7af4639962/pillow-13.0.0-cp313-cp313-win_amd64.whl": "9dda0788a9932776a75d8bcc020076edc308ce2508b51f6739a45e3158b3fc42",
    "https://files.pythonhosted.org/packages/23/44/7f39568959f5b2997bb888728423aeab00617cf8844f8126ec9ddeee86c2/pycairo-1.29.2-cp313-cp313-win_amd64.whl": "0b87aa05a50a2c8cf2489dffc1b12f88b6e2fe384075f8c799367625081ca3cd",
}


def add(z, path, data):
    if path in z.NameToInfo:
        raise ValueError(path)
    z.writestr(
        ZipInfo(path),
        data,
        compress_type=ZIP_DEFLATED if not path.endswith((".webp", ".png")) else 0,
    )


def linux(dest):
    dest.write_bytes(b"#!/usr/bin/env python3\n")
    with ZipFile(dest, "a") as z:
        for name in (
            COMMON + MEDIA + ["__main__.py", "terminal.py", "notebook.py", "choices.py"]
        ):
            add(z, name, (SRC / name).read_bytes())
        add(z, "NOTICE.md", (ROOT / "NOTICE.md").read_bytes())
    dest.chmod(0o755)


def package(cache, url, expected):
    path = cache / url.rsplit("/", 1)[1]
    if not path.exists():
        with urlopen(url, timeout=60) as response:
            data = response.read(24 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Unexpected download: {path.name}")
        path.write_bytes(data)
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Unexpected cached dependency: {path.name}")
    return path


def windows(dest, cache):
    cache.mkdir(exist_ok=True, parents=True)
    base = "Lulu-Windows/"
    rt = base + "runtime/"
    with ZipFile(dest, "w") as z, TemporaryDirectory() as tmp:
        exe = Path(tmp) / "Lulu.exe"
        subprocess.run(
            [
                "go",
                "build",
                "-trimpath",
                "-buildvcs=false",
                "-ldflags=-s -w -H=windowsgui",
                "-o",
                str(exe),
                "launcher.go",
            ],
            env=dict(os.environ, GOOS="windows", GOARCH="amd64", CGO_ENABLED="0"),
            cwd=WIN,
            check=True,
        )
        goroot = Path(
            subprocess.check_output(["go", "env", "GOROOT"], text=True).strip()
        )
        add(z, base + "Lulu.exe", exe.read_bytes())
        add(z, base + "NOTICE.md", (ROOT / "NOTICE.md").read_bytes())
        add(z, rt + "Go-LICENSE.txt", (goroot / "LICENSE").read_bytes())
        for url, digest in PACKAGES.items():
            with ZipFile(package(cache, url, digest)) as dep:
                for name in sorted(dep.namelist()):
                    if (
                        not name.endswith(("/", ".lib", ".h", ".pdb", ".pyc"))
                        and "__pycache__" not in name
                    ):
                        add(z, rt + name, dep.read(name))
        for name in COMMON + MEDIA:
            add(z, rt + name, (SRC / name).read_bytes())
        for name in ("lulu.py", "notes.py", "NotoSansSC.otf"):
            add(z, rt + name, (WIN / name).read_bytes())
        # Only ship known notices, even if local notes are present in this directory.
        for name in (
            "Cairo-LICENSE.txt",
            "Noto-LICENSE.txt",
            "pycairo-COPYING-LGPL-2.1.txt",
            "pycairo-COPYING-MPL-1.1.txt",
            "pycairo-COPYING.txt",
        ):
            add(z, rt + name, (WIN / "notices" / name).read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "target", choices=("linux", "windows", "all"), default="all", nargs="?"
    )
    parser.add_argument("--cache", type=Path, default=ROOT / "build" / "downloads")
    args = parser.parse_args()
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    files = []
    if args.target != "windows":
        files.append(dist / "Lulu-Linux.pyz")
        linux(files[-1])
    if args.target != "linux":
        files.append(dist / "Lulu-Windows-x64.zip")
        windows(files[-1], args.cache)
    hashes = ""
    for f in files:
        with ZipFile(f) as z:
            if z.testzip():
                raise ValueError(f.name)
        hashes += hashlib.sha256(f.read_bytes()).hexdigest() + "  " + f.name + "\n"
    print(hashes, end="")
    (dist / "SHA256SUMS.txt").write_bytes(hashes.encode())
