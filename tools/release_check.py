"""Package checks run from the release checkout, outside the publisher job."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import venv
import zipfile

DIST = Path("dist").resolve()
INDEX = "https://pypi.org/simple"
API = "https://pypi.org/pypi/agent2topic"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def artifacts():
    wheels = list(DIST.glob("*.whl"))
    require(len(wheels) == 1, "Expected one wheel")
    wheel = wheels[0]
    match = re.fullmatch(r"agent2topic-(\d+\.\d+\.\d+)-py3-none-any\.whl", wheel.name)
    require(match, "Expected a stable, universal Agent2Topic wheel")
    version = match[1]
    if os.getenv("GITHUB_REF_TYPE") == "tag":
        require(os.environ["GITHUB_REF_NAME"] == "v" + version, "Tag and wheel version differ")
    source = DIST / f"agent2topic-{version}.tar.gz"
    require(source.is_file(), "Missing source distribution")
    require({p.name for p in DIST.iterdir()} - {"SHA256SUMS.txt"} == {wheel.name, source.name},
            "Unexpected distribution file")
    return version, wheel, source


def inspect(version, wheel, source):
    skill = "skills/a2t-career/SKILL.md"
    packaged_skill = f"agent2topic-{version}.data/data/share/agent2topic/{skill}"
    with zipfile.ZipFile(wheel) as archive:
        payload = {p for p in archive.namelist() if ".dist-info/" not in p}
        expected = {p.relative_to("scripts").as_posix() for p in Path("scripts").glob("*.py")}
        expected.update("viewer_ui/" + name for name in
                        ("index.html", "viewer.css", "viewer.js", "recap.css", "recap.js",
                         "wrapped.css", "wrapped.js", "story_player.css", "story_player.js", "story_art.js",
                         "rewind-player.css", "rewind-player.html", "offline.js",
                         "letterbox.css", "instant.html", "instant.css", "instant.js",
                         "groups.js", "groups.css", "welcome.js", "welcome.css",
                         "storage.js", "storage.css",
                         "pulse.mp3", "prism.mp3", "orbit.mp3",
                         "dashboard.css", "dashboard-kit.js", "dashboard.js", "a2t.svg", "a2t.ico", "launcher.ps1", "__init__.py"))
        require(packaged_skill in payload and archive.read(packaged_skill) == Path(skill).read_bytes(),
                "Missing or changed career skill")
        payload.remove(packaged_skill)
        require(payload == expected, f"Unexpected or missing wheel files: {payload ^ expected}")
        for path in payload:
            require(archive.read(path) == (Path("scripts") / path).read_bytes(), f"Wheel mismatch: {path}")
    with tarfile.open(source) as archive:
        files = set()
        for member in archive:
            if member.isdir():
                continue
            require(member.isfile() and member.name.startswith(f"agent2topic-{version}/"), "Invalid archive")
            path = member.name.split("/", 1)[1]
            require(".." not in Path(path).parts, "Unsafe archive path")
            if path not in {"PKG-INFO", "setup.cfg"} and not path.startswith("scripts/agent2topic.egg-info/"):
                require(path in {"LICENSE", "README.md", "MANIFEST.in", "pyproject.toml", "tools/release_check.py", skill}
                        or path in {"scripts/" + item for item in payload}
                        or re.fullmatch(r"tests/test_\w+\.py", path)
                        or path == "tests/fixtures/reviews/expected.json", f"Unexpected source file: {path}")
                require(archive.extractfile(member).read() == Path(path).read_bytes(), f"Source mismatch: {path}")
            files.add(path)
        required = {"scripts/" + item for item in payload}
        required.update({"tools/release_check.py", "tests/fixtures/reviews/expected.json", skill})
        require(required <= files, "Incomplete source archive")
    print(f"Verified {version}: {len(payload) + 1} package files and {len(files)} source files.")


def pypi(version, wheel, source):
    expected = {p.name: sha256(p.read_bytes()).hexdigest() for p in (wheel, source)}
    for attempt in range(15):
        try:
            with urllib.request.urlopen(f"{API}/{version}/json", timeout=10) as response:
                data = json.load(response)
            actual = {f["filename"]: f["digests"]["sha256"] for f in data["urls"] if not f["yanked"]}
            require(all(expected.get(k) == v for k, v in actual.items()), "Different bytes already published")
            if actual == expected:
                print("Both PyPI hashes match the build.")
                return
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
        time.sleep(8)
    raise RuntimeError("PyPI files unavailable or incomplete")


def smoke(version, package, previous=None):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        venv.create(root, with_pip=True)
        exe = root / ("Scripts" if os.name == "nt" else "bin")
        py = exe / ("python.exe" if os.name == "nt" else "python")
        cli = exe / ("a2t.exe" if os.name == "nt" else "a2t")
        vault = root / "example"

        def install(spec):
            subprocess.run([py, "-I", "-m", "pip", "--isolated", "install", "--no-cache-dir",
                            "--disable-pip-version-check", "--index-url", INDEX,
                            "--only-binary=:all:", "--no-deps", "--upgrade", spec], cwd=root, check=True)

        def run(*args):
            return json.loads(subprocess.check_output(
                [cli, "--vault-dir", vault, *args, "--json"], cwd=root, text=True, encoding="utf-8"))

        if previous:
            install("agent2topic==" + previous)
            require(run("version")["version"] == previous, "Incorrect previous version")
            run("init")
            (vault / "Classification_Rules.md").write_text("| Demo | Parser | Tests | | | |\n", encoding="utf-8")
            run("append", "--path", "Demo/Parser/Tests", "--title", "Before", "--content", "Sample evidence.")
            sid = run("search", "--query", "Sample evidence")["results"][0]["source_id"]
            daily = next((vault / "Daily_Logs").rglob("*.md"))
            before = daily.read_bytes()
        install(package)
        require(run("version")["version"] == version, "Incorrect installed version")
        if previous:
            record = run("source", "--id", sid)
            require("Sample evidence." in record["content"] and daily.read_bytes() == before,
                    "Upgrade changed source or lost identity")
            require(run("append", "--path", "Demo/Parser/Tests", "--title", "After",
                        "--content", "Checked upgrade.", "--compact")["updated"], "Append failed")
        subprocess.run([py, "-I", "-m", "pip", "check"], check=True, cwd=root)


def verify(version, wheel=None):
    with urllib.request.urlopen(f"{API}/json", timeout=10) as response:
        releases = json.load(response)["releases"]

    def key(name):
        return tuple(map(int, name.split(".")))

    older = [name for name, files in releases.items() if re.fullmatch(r"\d+\.\d+\.\d+", name)
             and key(name) < key(version)
             and any(not f["yanked"] and f["packagetype"] == "bdist_wheel" for f in files)]
    require(older, "No previous wheel to upgrade")
    if not wheel:
        smoke(version, "agent2topic==" + version)
    smoke(version, wheel or "agent2topic==" + version, max(older, key=key))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("inspect", "install", "upgrade", "pypi", "verify"))
    mode = parser.parse_args().mode
    version, wheel, source = artifacts()
    if mode == "inspect":
        inspect(version, wheel, source)
    elif mode == "install":
        smoke(version, wheel)
    elif mode == "upgrade":
        verify(version, wheel)
    elif mode == "pypi":
        pypi(version, wheel, source)
    else:
        verify(version)
