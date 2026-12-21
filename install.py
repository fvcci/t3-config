#!/usr/bin/env python3
"""Apply this checkout's T3 profile without importing anyone's credentials."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
T3 = Path(os.environ.get("T3CODE_HOME") or HOME / ".t3").expanduser().resolve()
DATA = T3 / "userdata"
DOT = HOME / ".local/share/t3-dot" if T3 == (HOME / ".t3").resolve() else T3 / "t3-dot"
PYTHON = DOT / ".venv/bin/python"
BACKUP = T3 / "t3-config-backup.json"
# Write settings last so T3 never sees a reference to a missing provider.
FILES = {
    "dot-acp": DOT / "dot-acp",
    "dracula.webp": DATA / "themes/dracula.webp",
    "dracula.json": DATA / "themes/dracula.json",
    "settings.json": DATA / "settings.json",
}


def read(path):
    if path.is_symlink():
        raise ValueError(f"Refusing to replace a symlink: {path}")
    return path.read_bytes() if path.exists() else None


def replace(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    tmp = Path(f.name)
    try:
        with f:
            f.write(data)
        if path == FILES["dot-acp"]:
            tmp.chmod(0o700)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def executable(name):
    binary = shutil.which(name)
    if not binary:
        raise ValueError(f"Install {name} and put it on PATH first.")
    return str(Path(binary).absolute())


def find_devin(current):
    for candidate in (current.get("config", {}).get("commandPath"), shutil.which("devin")):
        if candidate and Path(candidate).is_absolute() and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    arch = {"arm64": "aarch64", "amd64": "x86_64"}.get(platform.machine().lower(), platform.machine().lower())
    target = f"{platform.system().lower()}-{arch}"
    paths = (T3 / "tools/devin").glob(f"*/{target}/bin/devin")
    return next((str(p) for p in sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)
                 if p.is_file() and os.access(p, os.X_OK)), None)


def profile(previous):
    settings = {} if previous is None else json.loads(previous)
    config = json.loads((ROOT / "config.json").read_bytes())
    favorites = config["favorites"]
    if not isinstance(favorites, list) or not all(
        isinstance(f, dict) and all(isinstance(f.get(k), str) and f[k] for k in ("provider", "model"))
        for f in favorites
    ):
        raise ValueError("Invalid favorites in config.json")
    if not isinstance(settings, dict) or not isinstance(settings.get("providerInstances", {}), dict):
        raise ValueError("Invalid T3 settings or providerInstances")
    providers = settings.setdefault("providerInstances", {})
    for key, spec in config["providerInstances"].items():
        current = providers.get(key, {})
        options = dict(spec["config"])
        if key == "acpRegistry_felix_dot":
            options.update(commandPath=str(PYTHON), commandArgs=[
                "-I", str(FILES["dot-acp"]), "--codex", executable("codex"), "--name", spec["displayName"],
            ])
        elif key == "acpRegistry_devin_cloud":
            binary = find_devin(current)
            if not binary:
                print("Devin CLI missing. Leaving Devin Cloud unchanged. Rerun after installing Devin.")
                continue
            options["commandPath"] = binary
        providers[key] = {**current, **spec, "config": {**current.get("config", {}), **options}}
    settings.update(favorites=favorites, defaultTheme="dracula")
    if previous is not None and json.loads(previous) == settings:
        return previous
    return (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode()


def dependencies():
    uv = executable("uv")
    DOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not PYTHON.exists():
        subprocess.run([uv, "venv", "--python", sys.executable, str(PYTHON.parents[1])], check=True)
    subprocess.run([uv, "pip", "install", "--python", str(PYTHON),
                    "pyte==0.8.2", "wcwidth==0.2.13"], check=True)
    subprocess.run([str(PYTHON), "-I", "-c", "import pyte, pty, termios, fcntl"], check=True)


def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def apply(restore, dry_run):
    before = {key: read(path) for key, path in FILES.items()}
    backup = read(BACKUP)
    if restore:
        if not backup:
            raise ValueError("No previous install to restore.")
        records = json.loads(backup)
        changes = {}
        for key, record in records.items():
            if digest(before[key]) != record["installed"]:
                raise ValueError(f"{FILES[key]} changed since installation. Restore stopped.")
            original = record["original"]
            changes[key] = None if original is None else base64.b64decode(original, validate=True)
        next_backup = None
    else:
        target = {k: (ROOT / k).read_bytes() for k in FILES if k != "settings.json"}
        json.loads(target["dracula.json"])
        compile(target["dot-acp"], "dot-acp", "exec")
        target["settings.json"] = profile(before["settings.json"])
        changes = {k: data for k, data in target.items() if data != before[k]}
        next_backup = json.dumps({
            k: {"installed": digest(data),
                "original": base64.b64encode(before[k]).decode() if before[k] is not None else None}
            for k, data in changes.items()
        }).encode()
    for key in changes:
        print("Would change" if dry_run else "Restoring" if restore else "Installing", FILES[key])
    if not changes:
        print("T3 profile already matches.")
    if dry_run:
        return
    if not restore:
        dependencies()
    if not changes:
        return
    written = []
    try:
        for key, path in FILES.items():
            if key not in changes:
                continue
            if read(path) != before[key]:
                raise ValueError(f"{path} changed during installation. Retry once T3 is idle.")
            replace(path, changes[key])
            written.append(key)
        replace(BACKUP, next_backup)
    except BaseException:
        for key in reversed(written):
            if read(FILES[key]) == changes[key]:
                replace(FILES[key], before[key])
        raise
    print("Restored previous files." if restore else f"Previous files saved locally in {BACKUP}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="list file changes without writing")
    mode.add_argument("--restore", action="store_true", help="undo the last install that changed files")
    mode.add_argument("--sync", action="store_true", help="fast-forward this checkout and run its installer")
    args = parser.parse_args()
    if os.name != "posix" or sys.version_info < (3, 10):
        parser.error("Use Python 3.10+ on macOS, Linux or WSL with T3 running there.")
    if args.sync:
        if not (ROOT / ".git").exists() or subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
            parser.error("Sync requires a clean Git checkout.")
        subprocess.run(["git", "pull", "--ff-only"], cwd=ROOT, check=True)
        os.execv(sys.executable, [sys.executable, str(ROOT / "install.py")])
    apply(args.restore, args.dry_run)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"t3-config: {exc}")
