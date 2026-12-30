"""Release discovery and explicitly approved, manager-specific upgrades."""

from contextlib import nullcontext
from dataclasses import dataclass
import hashlib
import http.client
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

from atomic_io import atomic_write_text
import collection_policy
from hierarchical_classifier import METADATA_SCHEMA_VERSION, load_metadata, parse_rules_from_markdown
from process_lock import VaultProcessLock
import recording_queue
from workspace_paths import resolve_active_workspace_dir, resolve_workspace_state_dir

REPO = "Rubidius37/Agent2Topic"
ROOT = Path(__file__).resolve().parent
CACHE_LOCK = threading.Lock()
LOOKUP_ERRORS = (OSError, http.client.HTTPException, KeyError, ValueError, TypeError, AttributeError)


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){2}", value):
        raise ValueError("Expected a stable release number such as 1.3.0.")
    return tuple(map(int, value.split(".")))


@dataclass(frozen=True)
class Installation:
    manager: str
    checkout: Path | None = None

    @property
    def channel(self):
        return "github" if self.manager in ("git", "source") else "pypi"


def detect():
    # An editable install runs the checkout, even when its dist-info is stale.
    if ROOT.name == "scripts" and (ROOT.parent / "pyproject.toml").is_file():
        if (ROOT.parent / ".git").exists():
            return Installation("git", ROOT.parent)
        return Installation("source")
    try:
        dist = importlib.metadata.distribution("agent2topic")
    except importlib.metadata.PackageNotFoundError:
        return Installation("source")
    if Path(dist.locate_file("a2t_upgrade.py")).resolve() != Path(__file__).resolve():
        return Installation("source")
    prefix = Path(sys.prefix)
    if (prefix / "uv-receipt.toml").is_file():
        return Installation("uv" if prefix.name.lower() == "agent2topic" else "unknown")
    if (prefix / "pipx_metadata.json").is_file():
        return Installation("pipx" if prefix.name.lower() == "agent2topic" else "unknown")
    installer = (dist.read_text("INSTALLER") or "").strip()
    return Installation("pip" if installer == "pip" else "unknown")


def query(channel, current, *, repo=REPO, pin=None, timeout=5):
    if pin:
        version_tuple(pin)
    if channel == "github":
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError("Invalid GitHub owner/repo.")
        suffix = f"tags/v{pin}" if pin else "latest"
        url = f"https://api.github.com/repos/{repo}/releases/{suffix}"
    else:
        suffix = f"/{pin}" if pin else ""
        url = f"https://pypi.org/pypi/agent2topic{suffix}/json"
    req = urllib.request.Request(url, headers={"User-Agent": f"agent2topic/{current}"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        data = json.loads(response.read())
    if channel == "github":
        version = data["tag_name"].removeprefix("v")
        if data.get("draft") or data.get("prerelease"):
            raise ValueError("Not a stable GitHub release.")
    else:
        version = data["info"]["version"]
        if not any(f["packagetype"] == "bdist_wheel" and not f.get("yanked")
                   for f in data["urls"]):
            raise ValueError("No active PyPI wheel for this release.")
    version_tuple(version)
    if pin and version != pin:
        raise ValueError("The release does not match the requested version.")
    return version


def _daily(channel, current, repo):
    base = os.getenv("LOCALAPPDATA" if os.name == "nt" else "XDG_CACHE_HOME")
    folder = (Path(base) if base else Path.home() / ".cache") / "agent2topic"
    key = hashlib.sha256(f"{channel}/{repo}".encode()).hexdigest()[:16]
    path = folder / f"release-{key}.json"
    with CACHE_LOCK:
        now = time.time()
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if 0 <= now - cached["time"] < 86400:
                if cached["version"] is not None:
                    version_tuple(cached["version"])
                return cached["version"]
        except (OSError, KeyError, TypeError, ValueError):
            pass
        try:
            result = query(channel, current, repo=repo, timeout=2)
        except LOOKUP_ERRORS:
            result = None
        atomic_write_text(path, json.dumps({"time": now, "version": result}))
        return result


def version_info(current, *, check=False, automatic=False, repo=None):
    install = detect()
    override = None if automatic else (repo or os.getenv("AGENT2TOPIC_GITHUB_REPO")
                                       or os.getenv("PAGENT_GITHUB_REPO"))
    channel = "github" if override else install.channel
    repo = override or REPO
    managed = install.manager not in ("source", "unknown") and not (
        override and (override != REPO or install.channel != "github"))
    info = dict(version=current, manager=install.manager, channel=channel, checked_remote=False,
                upgrade_commands=["a2t upgrade"] if managed else [])
    if not check and not automatic:
        return info
    if automatic and os.getenv("AGENT2TOPIC_NO_UPDATE_CHECK"):
        return info
    try:
        latest = _daily(channel, current, repo) if automatic else query(channel, current, repo=repo)
        if latest:
            info.update(checked_remote=True, latest_version=latest, latest_tag=f"v{latest}",
                        update_available=version_tuple(latest) > version_tuple(current))
            if channel == "github":
                info.update(repo=repo, release_url=f"https://github.com/{repo}/releases/tag/v{latest}")
            else:
                info["release_url"] = f"https://pypi.org/project/agent2topic/{latest}/"
    except LOOKUP_ERRORS + (RuntimeError,) as exc:
        info.update(check_error=str(exc), update_available=False, latest_version=None)
    return info


def _workspace(explicit):
    try:
        vault = resolve_active_workspace_dir(ROOT, explicit_vault_dir=explicit)
    except ValueError:
        if explicit is not None:
            raise
        return None
    rules = Path(vault) / "Classification_Rules.md"
    if not rules.is_file() or parse_rules_from_markdown(str(rules)).errors:
        raise ValueError("Check the workspace path and classification rules before upgrading.")
    state = Path(resolve_workspace_state_dir(ROOT, vault))
    schema = load_metadata(state / "organizer_metadata.json").get("schema_version", 0)
    if type(schema) is not int or not 0 <= schema <= METADATA_SCHEMA_VERSION:
        raise ValueError("Unsupported workspace metadata version.")
    if recording_queue.pending(vault)[0]:
        raise ValueError("Unfinished recordings. Run 'a2t recover' before upgrading.")
    if collection_policy.status(vault).get("held"):
        raise ValueError("Held recordings. Review 'a2t policy status' before upgrading.")
    return vault


def _run(args, *, capture=False):
    try:
        result = subprocess.run(args, check=True, stdin=subprocess.DEVNULL, cwd=sys.prefix, env=os.environ.copy(),
                                capture_output=True, text=True, errors="replace")
    except (subprocess.CalledProcessError, OSError) as exc:
        raise RuntimeError(f"{Path(args[0]).name} failed. Check the installation and manager settings.") from exc
    return result.stdout.strip() if capture else None


def _git_check(root):
    git = ["git", "-C", str(root)]
    if _run(git + ["status", "--porcelain"], capture=True):
        raise ValueError("Save local changes before upgrading the checkout.")
    origin = _run(git + ["remote", "get-url", "origin"], capture=True)
    if origin.removesuffix(".git") not in (f"https://github.com/{REPO}", f"git@github.com:{REPO}"):
        raise ValueError("Only an official Agent2Topic checkout can be upgraded.")
    if _run(git + ["branch", "--show-current"], capture=True) != "main":
        raise ValueError("Switch to main before upgrading the checkout.")
    return git


def commands(install, target):
    version_tuple(target)
    spec = f"agent2topic=={target}"
    if install.manager == "git":
        git = _git_check(install.checkout)
        return [git + ["fetch", "--no-tags", "origin", f"refs/tags/v{target}"],
                git + ["merge", "--ff-only", "FETCH_HEAD"]]
    if install.manager == "pip":
        return [[sys.executable, "-m", "pip", "install", "--upgrade", "--only-binary=:all:", spec]]
    if install.manager in ("uv", "pipx"):
        tool = install.manager
        if not shutil.which(tool):
            raise ValueError(f"Cannot find {tool} on PATH.")
        location = (["uv", "tool", "dir"] if tool == "uv"
                    else ["pipx", "environment", "--value", "PIPX_LOCAL_VENVS"])
        managed = _run(location, capture=True)
        if not managed or (Path(managed) / "agent2topic").resolve() != Path(sys.prefix).resolve():
            raise ValueError(f"{tool} points to a different tool environment.")
        return [[tool, *(["tool"] if tool == "uv" else []), "upgrade", spec]]
    raise ValueError("Unmanaged installation. Upgrade with the original installer.")


def _apply(install, steps, target):
    if install.manager == "git":
        _run(steps[0])
        git = _git_check(install.checkout)
        commit = _run(git + ["rev-parse", "--verify", "FETCH_HEAD^{commit}"], capture=True)
        _run(git + ["merge-base", "--is-ancestor", "HEAD", commit])
        if _run(git + ["diff", "--name-only", "HEAD", commit, "--", "Workspace"], capture=True):
            raise ValueError("Release changes bundled workspace files. Review them manually.")
        _run([*steps[1][:-1], commit])
        probe = [sys.executable, "-B", str(install.checkout / "scripts" / "agent_cli.py"), "--version"]
    else:
        _run(steps[0])
        probe = [sys.executable, "-E", "-B", "-c",
                 "import agent_cli; print('agent2topic', agent_cli.PAGENT_VERSION)"]
    if _run(probe, capture=True) != f"agent2topic {target}":
        raise RuntimeError("Installation could not be verified. Check 'a2t --version'.")


def _install(vault, install, steps, target):
    with VaultProcessLock(vault, "upgrade") if vault else nullcontext():
        if vault:
            _workspace(vault)
        _apply(install, steps, target)


def _windows_worker(launcher, target, vault, manager, receipt):
    # The console launcher keeps its own executable locked until Python exits.
    # Wait for it to become writable before the installer uninstalls anything.
    try:
        for _ in range(100):
            try:
                for directory in {Path(launcher).parent, Path(sys.executable).parent}:
                    for name in ("a2t.exe", "agent2topic.exe"):
                        path = directory / name
                        if path.is_file():
                            with path.open("r+b"):
                                pass
                break
            except PermissionError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Close other Agent2Topic commands and retry.")
        install = detect()
        if install.manager != manager or manager not in ("pip", "uv", "pipx"):
            raise RuntimeError("Installation changed. Run upgrade again.")
        _install(vault or None, install, commands(install, target), target)
        result = dict(status="upgraded", version=target)
    except Exception as exc:
        result = dict(status="error", message=str(exc))
    atomic_write_text(receipt, json.dumps(result))


def _defer(launcher, vault, manager, target):
    receipt = Path(tempfile.mkdtemp(prefix="a2t-upgrade-")) / "result.json"
    atomic_write_text(receipt, json.dumps(dict(status="started", target=target)))
    subprocess.Popen(
        [sys.executable, "-E", "-c", "from a2t_upgrade import _windows_worker; "
         "import sys; _windows_worker(*sys.argv[1:])",
         str(launcher), target, vault or "", manager, str(receipt)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW, cwd=sys.prefix,
    )
    return str(receipt)


def upgrade(current, args):
    install = detect()
    if args.version is not None and version_tuple(args.version) < version_tuple(current):
        raise ValueError("Downgrades can remove workspace protection and are not supported.")
    vault = _workspace(args.vault_dir)
    try:
        target = query(install.channel, current, pin=args.version)
    except LOOKUP_ERRORS as exc:
        raise RuntimeError("Could not verify a stable release. Check the version and connection.") from exc
    info = dict(manager=install.manager, version=current, target=target, workspace_checked=bool(vault))
    if version_tuple(target) <= version_tuple(current):
        return dict(status="current", **info)
    steps = commands(install, target)
    info["commands"] = steps
    if args.dry_run:
        return dict(status="planned", **info)
    if not args.yes:
        if args.json or not sys.stdin.isatty():
            raise ValueError("Inspect --dry-run and use --yes to confirm a noninteractive upgrade.")
        print(f"Upgrade {current} to {target} via {install.manager}?")
        if not vault:
            print("No workspace detected. No recording queue checked.")
        for step in steps:
            print(subprocess.list2cmdline(step))
        if input("Proceed [y/N]? ").strip().lower() not in ("y", "yes"):
            return dict(status="cancelled", **info)
    if os.name == "nt" and install.manager != "git":
        launcher = Path(sys.argv[0]).with_suffix(".exe")
        if launcher.name.lower() in ("a2t.exe", "agent2topic.exe") and launcher.is_file():
            receipt = _defer(launcher.resolve(), vault, install.manager, target)
            return dict(status="started", result_file=receipt, **info)
    _install(vault, install, steps, target)
    return dict(status="upgraded", **info)
