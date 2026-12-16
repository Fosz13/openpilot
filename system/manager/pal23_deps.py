"""Build fallback for pal23. Never modify system Python or replace native controls."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from urllib.request import urlopen
import zipfile

manifest = Path(__file__).with_name("pal23_wheels.json").read_bytes()
PINS = json.loads(manifest)


def download(url, size):
  with urlopen(url, timeout=60) as response:
    return response.read(size + 1)


def unpack(root, name, data):
  _, sha, size = PINS[name]
  if len(data) != size or hashlib.sha256(data).hexdigest() != sha:
    raise ValueError(f"{name} archive failed verification")
  allowed = {name, "casadi"} if name == "acados" else {name}
  with zipfile.ZipFile(io.BytesIO(data)) as archive:
    for entry in archive.infolist():
      rel = Path(entry.filename.split(".data/purelib/", 1)[-1])
      if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("Invalid wheel path")
      if entry.is_dir() or not rel.parts or rel.parts[0] not in allowed:
        continue
      dest = root / rel
      dest.parent.mkdir(parents=True, exist_ok=True)
      dest.write_bytes(archive.read(entry))
      if (entry.external_attr >> 16) & 0o111:
        dest.chmod(0o755)
  for pkg in allowed:
    if not (root / pkg / "__init__.py").is_file():
      raise ValueError(f"Missing {pkg} in {name}")


def prepare(cache, missing, fetch=download):
  if not missing:
    return None
  key = hashlib.sha256(manifest + json.dumps(sorted(missing)).encode()).hexdigest()
  target = cache / key
  if not target.exists():
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
      stage = Path(tmp) / "packages"
      for name in sorted(missing):
        url, _, size = PINS[name]
        print(f"Restoring {name}", file=sys.stderr, flush=True)
        unpack(stage, name, fetch(url, size))
      stage.rename(target)
  return target


def main():
  missing = {name for name in PINS if importlib.util.find_spec(name) is None}
  if importlib.util.find_spec("casadi") is None:
    missing.add("acados")
  if not missing:
    return
  if platform.machine() != "aarch64" or sys.version_info[:2] != (3, 12):
    raise RuntimeError("pal23 fallback needs ARM64 Python 3.12")
  target = prepare(Path("/data/pal23-build-deps"), missing)
  env = os.environ.copy()
  env["PYTHONPATH"] = str(target) + os.pathsep + env.get("PYTHONPATH", "")
  check = "import " + ", ".join(PINS) + "\nfrom casadi import SX, vertcat\nacados.smoketest()"
  subprocess.run([sys.executable, "-c", check], env=env, check=True, stdout=sys.stderr)
  print(target)


if __name__ == "__main__":
  main()
