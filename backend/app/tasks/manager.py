"""Persistent local jobs with one compute worker and per-case exclusion.

Run one ASGI process. This local queue does not require Redis. Interrupted tasks
are failed explicitly on restart and can be resubmitted in a new directory.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from threading import RLock
from uuid import uuid4

from backend.app.services.pipeline_service import reconstruct_case, segment_case
from backend.algorithms.reconstruction.pipeline import MeshQualityError

logger = logging.getLogger(__name__)
ACTIVE = {"PENDING", "RUNNING"}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


class TaskManager:
    def __init__(self, root, model_cache):
        self.root = Path(root)
        self.model_cache = Path(model_cache)
        self.lock = RLock()
        self.cases = {}
        self.tasks = {}
        self.root.mkdir(parents=True, exist_ok=True)
        for path in self.root.glob("cases/*/case.json"):
            case = json.loads(path.read_text(encoding="utf-8"))
            self.cases[case["case_id"]] = case
        for path in self.root.glob("tasks/*/task.json"):
            task = json.loads(path.read_text(encoding="utf-8"))
            if task["status"] in ACTIVE:
                task.update(status="FAILED", error={"code": "WORKER_RESTARTED", "message": "服务重启，任务已中断，请重新提交。"}, finished_at=utc_now())
                save_json(path, task)
            self.tasks[task["task_id"]] = task
        for case in self.cases.values():
            if case.get("active_task_id"):
                case["active_task_id"] = None
                self._save_case(case)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="med3d-compute")

    def close(self):
        self.executor.shutdown(wait=True)

    def case_dir(self, case_id):
        # Only IDs already resolved through the case/task registries are used.
        return self.root / "cases" / case_id

    def task_dir(self, task_id):
        return self.root / "tasks" / task_id

    def _save_case(self, case):
        save_json(self.case_dir(case["case_id"]) / "case.json", case)

    def _save_task(self, task):
        save_json(self.task_dir(task["task_id"]) / "task.json", task)

    def add_case(self, case):
        with self.lock:
            self._save_case(case)
            self.cases[case["case_id"]] = case

    def list_cases(self):
        with self.lock:
            return deepcopy(sorted(self.cases.values(), key=lambda c: c["created_at"], reverse=True))

    def get_case(self, case_id):
        with self.lock:
            return deepcopy(self.cases[case_id])

    def get_task(self, task_id):
        with self.lock:
            return deepcopy(self.tasks[task_id])

    def submit(self, case_id, kind, parameters):
        with self.lock:
            case = self.cases[case_id]
            if case.get("active_task_id"):
                raise ValueError("该病例已有进行中的任务，请等待完成。")
            source_task_id = case.get("segmentation_task_id") if kind == "reconstruction" else None
            if kind == "reconstruction" and not source_task_id:
                raise ValueError("请先完成分割，再创建三维重建任务。")
            if kind == "segmentation" and parameters["method"] == "liver-ai" and case["geometry"]["modality"] != "CT":
                raise ValueError("肝脏 AI 仅接受 CT/HU 影像。")
            task_id = str(uuid4())
            task = {
                "task_id": task_id, "case_id": case_id, "kind": kind,
                "status": "PENDING", "parameters": parameters,
                "source_task_id": source_task_id, "created_at": utc_now(),
                "started_at": None, "finished_at": None, "error": None, "result": None,
            }
            self._save_task(task)
            self.tasks[task_id] = task
            case["active_task_id"] = task_id
            case["latest_task_id"] = task_id
            case["reconstruction_task_id"] = None
            if kind == "segmentation":
                case["segmentation_task_id"] = None
            self._save_case(case)
            self.executor.submit(self._run, task_id)
            return deepcopy(task)

    def _run(self, task_id):
        with self.lock:
            task = self.tasks[task_id]
            task.update(status="RUNNING", started_at=utc_now())
            self._save_task(task)
            case = deepcopy(self.cases[task["case_id"]])
        try:
            output = self.task_dir(task_id) / "result"
            if task["kind"] == "segmentation":
                result = segment_case(
                    self.case_dir(task["case_id"]) / "source.nii.gz", output,
                    task["parameters"], modality=case["geometry"]["modality"], model_cache=self.model_cache,
                )
            else:
                source_task = self.get_task(task["source_task_id"])
                result = reconstruct_case(
                    self.task_dir(source_task["task_id"]) / "result/mask.nii.gz", output,
                    task["parameters"], label_id=source_task["result"]["target"]["label_id"],
                    case_info={"anon_code": task["case_id"], "modality": case["geometry"]["modality"],
                               "body_part": source_task["result"]["target"]["name"]},
                    source_volume_mm3=source_task["result"]["target"]["volume_mm3"],
                )
            result["downloads"] = {name: f"/api/tasks/{task_id}/files/{name}" for name in result["files"]}
            with self.lock:
                task.update(status="SUCCESS", result=result, finished_at=utc_now())
                self._save_task(task)
                self.cases[task["case_id"]][f"{task['kind']}_task_id"] = task_id
        except Exception as exc:
            logger.exception("Task %s failed", task_id)
            code = "INVALID_INPUT" if isinstance(exc, ValueError) else "SERVICE_ERROR"
            if isinstance(exc, MeshQualityError):
                code = "MESH_QUALITY_FAILED"
            if "MODEL_NOT_AVAILABLE" in str(exc) or isinstance(exc, ImportError):
                code = "MODEL_NOT_AVAILABLE"
            with self.lock:
                task.update(status="FAILED", error={"code": code, "message": str(exc)}, finished_at=utc_now())
                self._save_task(task)
        finally:
            with self.lock:
                case = self.cases[task["case_id"]]
                case["active_task_id"] = None
                self._save_case(case)
