"""Report the local CPU/AI/reconstruction runtime without changing the environment."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import os


def package(name):
    try:
        return version(name)
    except PackageNotFoundError:
        return "MISSING"


def main():
    print("Python environment")
    print(f"  python: {os.sys.version.split()[0]}")
    for name in ("numpy", "scipy", "scikit-image", "trimesh", "fastapi", "TotalSegmentator", "nnunetv2", "torch"):
        print(f"  {name}: {package(name)}")

    try:
        import torch
        print(f"  torch CPU runtime: yes; CUDA available: {torch.cuda.is_available()}")
    except ImportError:
        print("  torch CPU runtime: MISSING")

    cache = Path(os.environ.get("MED3D_MODEL_CACHE", "models/totalsegmentator"))
    print(f"Model cache: {cache.resolve()}")
    for identifier in (297, 298):
        found = list((cache / "nnunet" / "results").glob(
            f"Dataset{identifier}_*/**/checkpoint_final.pth"))
        print(f"  Dataset{identifier} weights: {'OK' if found else 'MISSING'}")
    print("Use /api/capabilities for the same checks from the running backend.")


if __name__ == "__main__":
    main()