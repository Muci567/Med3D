"""Write-once experiment plans/results with an append-only event journal."""
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import socket
import sys

from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, write_json


class ExperimentLog:
    def __init__(self, directory, plan_hash):
        self.directory = directory
        self.plan_hash = plan_hash
        self.finished = False

    @classmethod
    def create(cls, directory, plan, *, source_root):
        serialized = json.dumps(plan, ensure_ascii=False, indent=2, allow_nan=False)
        directory, source_root = Path(directory).resolve(), Path(source_root).resolve()
        directory.mkdir(parents=True, exist_ok=False)
        (directory / "plan.json").write_text(serialized, encoding="utf-8")
        files = sorted([*source_root.glob("backend/**/*.py"), *source_root.glob("scripts/*.py"),
                        source_root / "pyproject.toml"])
        hashes = {}
        for source in files:
            if not source.is_file() or "tests" in source.parts or "__pycache__" in source.parts:
                continue
            relative = source.relative_to(source_root)
            destination = directory / "code" / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.read_bytes())
            hashes[relative.as_posix()] = sha256_file(destination)
        packages = {}
        for name in ("TotalSegmentator", "torch", "nnunetv2", "numpy", "scipy", "nibabel", "SimpleITK"):
            try:
                packages[name] = version(name)
            except PackageNotFoundError:
                packages[name] = None
        write_json(directory / "provenance.json", {"git": git_revision(), "code_sha256": hashes,
                   "python": sys.version, "python_executable": sys.executable,
                   "hostname": socket.gethostname(), "packages": packages})
        log = cls(directory, sha256_file(directory / "plan.json"))
        log.event("registered", plan_sha256=log.plan_hash, provenance_sha256=sha256_file(directory / "provenance.json"))
        return log

    def event(self, name, **details):
        if self.finished:
            raise RuntimeError("This experiment is finished; create a new attempt.")
        if sha256_file(self.directory / "plan.json") != self.plan_hash:
            raise ValueError("The registered experiment plan was changed.")
        entry = {"at_utc": datetime.now(timezone.utc).isoformat(), "event": name, **details}
        line = json.dumps(entry, ensure_ascii=False, allow_nan=False)
        with (self.directory / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary = self.directory / "state.json.tmp"
        write_json(temporary, entry)
        temporary.replace(self.directory / "state.json")

    def finish(self, result):
        self.event("finishing", status=result["status"])
        with (self.directory / "result.json").open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        self.event("finished", status=result["status"], result_sha256=sha256_file(self.directory / "result.json"))
        self.finished = True
