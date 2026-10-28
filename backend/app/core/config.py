"""Local configuration; importing this module does not create files."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[3]
WORKSPACE_DIR = Path(os.environ.get("MED3D_WORKSPACE", BASE_DIR / "workspace")).resolve()
MODEL_CACHE = Path(os.environ.get("MED3D_MODEL_CACHE", BASE_DIR / "models/totalsegmentator")).resolve()
