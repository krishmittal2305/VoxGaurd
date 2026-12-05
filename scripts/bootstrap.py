"""Initialize the locked Python environment and execute a repository task."""
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import time
import venv

ROOT = Path(__file__).resolve().parents[1]


def main():
    started = time.perf_counter()
    if sys.version_info[:2] != (3, 12):
        sys.exit("VoxGuard requires Python 3.12. Use python3.12 or py -3.12.")
    task = sys.argv[1] if len(sys.argv) > 1 else "run"
    lock = ROOT / "requirements.lock"
    directory = Path(os.environ.get("VOXGUARD_VENV", ROOT / ".venv"))
    python = directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    stamp = directory / ".voxguard-lock"
    digest = hashlib.sha256(lock.read_bytes()).hexdigest()
    cold = not python.exists()
    if cold or not stamp.exists() or stamp.read_text().strip() != digest:
        if importlib.util.find_spec("uv"):
            if cold:
                subprocess.run([sys.executable, "-m", "uv", "venv", "--python", sys.executable, str(directory)], check=True)
            subprocess.run([sys.executable, "-m", "uv", "pip", "sync", "--python", str(python),
                            "--require-hashes", str(lock)], check=True)
        else:
            if cold:
                venv.EnvBuilder(with_pip=True).create(directory)
            subprocess.run([str(python), "-m", "ensurepip", "--upgrade"], check=True)
            subprocess.run([str(python), "-m", "pip", "install", "--disable-pip-version-check",
                            "--only-binary=:all:", "--require-hashes", "-r", str(lock)], check=True)
        stamp.write_text(digest+"\n")
    env = dict(os.environ, PYTHONPATH=str(ROOT/"src"), PYTHONUTF8="1",
               VOXGUARD_SETUP_SECONDS=str(time.perf_counter()-started), VOXGUARD_NEW_VENV=str(cold))
    result = subprocess.run([str(python), str(ROOT/"scripts/workflow.py"), task], cwd=ROOT, env=env)
    print(f"VoxGuard {task} elapsed {time.perf_counter()-started:.3f} seconds.", flush=True)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
