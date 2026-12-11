"""scripts/publish-data.sh (dry run): the drawn pictures (contract 2.44) leave the daily data bundle and travel in their
own bundle, made from a manifest of the picture files, the same bytes for the same pictures."""
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (shutil.which("node") and shutil.which("tar") and shutil.which("bash")),
                                reason="needs bash, node and tar")


def _export(tmp_path: Path) -> Path:
    data = tmp_path / "x" / "data"
    (data / "projects").mkdir(parents=True)
    (data / "rail" / "projects").mkdir(parents=True)
    (data / "index.json").write_text(json.dumps({"generated_at": "2026-12-12T02:00:00+00:00",
                                                 "contract_version": "2.44", "today": "2026-12-12"}))
    for i in range(1000):
        (data / "projects" / f"p-{i}.json").write_text(json.dumps({"id": f"p-{i}"}))
    for name in ("p-1", "p-2", "corridor-a"):
        (data / "projects" / f"{name}.webp").write_bytes(b"RIFF" + os.urandom(64))
    (data / "rail" / "projects" / "rail-x.webp").write_bytes(b"RIFF" + os.urandom(64))
    return data


def _run(data: Path, work: Path) -> str:
    env = {**os.environ, "DRY_RUN": "1", "DATA_DIR": str(data), "PUBLISH_WORK": str(work)}
    p = subprocess.run(["bash", str(ROOT / "scripts" / "publish-data.sh")], env=env, capture_output=True, text=True,
                       timeout=300)
    assert p.returncode == 0, p.stderr + p.stdout
    return p.stdout


def _members(path: Path) -> list[str]:
    if path.suffix == ".zst":
        raw = subprocess.run(["zstd", "-dc", str(path)], capture_output=True, check=True).stdout
        out = subprocess.run(["tar", "-tf", "-"], input=raw, capture_output=True, check=True).stdout
    else:
        out = subprocess.run(["tar", "-tf", str(path)], capture_output=True, check=True).stdout
    return [m for m in out.decode().splitlines() if not m.endswith("/")]


def test_pictures_leave_the_data_bundle_for_their_own(tmp_path):
    data = _export(tmp_path)
    out = _run(data, tmp_path / "w1")
    work = tmp_path / "w1"
    bundle = json.loads((work / "site-data.json").read_text())
    assert bundle["files"] == 1001                                  # the pictures are not counted in the data
    members = _members(work / bundle["asset"])
    assert "data/index.json" in members and not [m for m in members if m.endswith(".webp")]
    pointer = json.loads((work / "site-pictures.json").read_text())
    assert pointer["files"] == 4 and pointer["asset"] == f"site-pictures-{pointer['manifest_sha256'][:12]}.tar"
    pic_tar = work / pointer["asset"]
    assert hashlib.sha256(pic_tar.read_bytes()).hexdigest() == pointer["sha256"]
    assert pointer["size"] == pic_tar.stat().st_size
    assert sorted(_members(pic_tar)) == ["data/projects/corridor-a.webp", "data/projects/p-1.webp",
                                         "data/projects/p-2.webp", "data/rail/projects/rail-x.webp", "pictures.json"]
    with tarfile.open(pic_tar) as t:
        manifest = json.load(t.extractfile("pictures.json"))
        got = t.extractfile("data/rail/projects/rail-x.webp").read()
    entry = next(f for f in manifest["files"] if f["path"] == "data/rail/projects/rail-x.webp")
    assert entry["sha256"] == hashlib.sha256(got).hexdigest() and entry["size"] == len(got)
    assert hashlib.sha256((work / "pictures.json").read_bytes()).hexdigest() == pointer["manifest_sha256"]
    assert "4 pictures" in out
    # the same pictures, packed again: the same bundle, byte for byte (its name and sha256 do not move)
    os.utime(data / "projects" / "p-1.webp", (1, 1))
    _run(data, tmp_path / "w2")
    again = json.loads((tmp_path / "w2" / "site-pictures.json").read_text())
    assert (again["asset"], again["sha256"]) == (pointer["asset"], pointer["sha256"])
    # one picture changed: a new manifest, a new bundle
    (data / "projects" / "p-2.webp").write_bytes(b"RIFF" + os.urandom(64))
    _run(data, tmp_path / "w3")
    assert json.loads((tmp_path / "w3" / "site-pictures.json").read_text())["asset"] != pointer["asset"]
