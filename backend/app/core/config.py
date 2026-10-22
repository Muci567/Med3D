import os
from pathlib import Path

class Settings:
    PROJECT_NAME = "MedRecon"
    API_V1_STR = "/api/v1"
    # 自动获取项目根目录
    BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
    WORKSPACE_DIR = BASE_DIR / "workspace"
    
    def __init__(self):
        self.WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

settings = Settings()