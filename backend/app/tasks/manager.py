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

from backend.app.services.pipeline_service import analyze_case, edit_case, edit_model_case, reconstruct_case, segment_case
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
            task = deepcopy(self.tasks[task_id])
            if task["status"] == "SUCCESS" and task["kind"] in {"segmentation", "mask-edit"}:
                # Resolve legacy edit tasks too, without rewriting published files.
                source, seen = task, set()
                while source["task_id"] not in seen:
                    seen.add(source["task_id"])
                    if source["kind"] == "segmentation":
                        task["result"]["segmentation_parameters"] = deepcopy(source["parameters"])
                        break
                    source = self.tasks.get(source.get("source_task_id"))
                    if not source or source["case_id"] != task["case_id"] or source["status"] != "SUCCESS":
                        break
            return task

    def versions(self, case_id):
        with self.lock:
            return deepcopy(sorted([
                {"task_id": task["task_id"], "created_at": task["created_at"],
                 "method": task["result"]["method"], "source_task_id": task.get("source_task_id"),
                 "run_id": task["result"].get("run_id"), "lineage": task["result"].get("lineage", {}),
                 "changed_voxels": task["result"].get("changed_voxels", 0)}
                for task in self.tasks.values()
                if task["case_id"] == case_id and task.get("kind") in {"segmentation", "mask-edit"}
                and task["status"] == "SUCCESS"
            ], key=lambda task: task["created_at"], reverse=True))

    def submit(self, case_id, kind, parameters):
        with self.lock:
            if kind not in {"segmentation", "mask-edit", "reconstruction", "centerline", "tissues", "mesh-edit"}:
                raise ValueError("未知任务类型。")
            case = self.cases[case_id]
            if case.get("active_task_id"):
                raise ValueError("该病例已有进行中的任务，请等待完成。")
            source_task_id = case.get("segmentation_task_id") if kind != "segmentation" else None
            if kind != "segmentation" and not source_task_id:
                raise ValueError("请先完成分割，再创建三维重建任务。")
            if parameters.get("source_task_id") and parameters["source_task_id"] != source_task_id:
                raise ValueError("分割版本已变化，请刷新病例后重试。")
            if kind == "mesh-edit":
                model_id = parameters["source_model_task_id"]
                model = self.tasks.get(model_id)
                if (model_id != case.get("reconstruction_task_id") or not model or model["status"] != "SUCCESS"
                        or model["case_id"] != case_id or model["source_task_id"] != source_task_id):
                    raise ValueError("模型版本已变化或不属于当前分割，请刷新病例后重试。")
            target_label_id = None
            if source_task_id:
                source = self.tasks[source_task_id]
                targets = source["result"].get("targets", [source["result"]["target"]])
                target_label_id = parameters.get("label_id") or source["result"]["target"]["label_id"]
                selected = next((target for target in targets if target["label_id"] == target_label_id), None)
                if kind == "mesh-edit":
                    target_label_id = model["result"]["manifest"]["label_id"]
                if kind in {"reconstruction", "centerline"} and (selected is None or not selected["voxel_count"]):
                    raise ValueError("所选标签为空或未注册，不能重建。")
                if kind == "tissues":
                    present = {t["label_id"] for t in targets if t["voxel_count"]}
                    ids = parameters.get("label_ids")
                    if ids is None:
                        parameters = {**parameters, "label_ids": sorted(present)}
                    if not parameters["label_ids"] or not set(parameters["label_ids"]).issubset(present):
                        raise ValueError("所选组织标签为空或未注册。")
                if kind == "mask-edit":
                    if any(operation["label_id"] not in {target["label_id"] for target in targets}
                           for operation in parameters.get("operations", [])):
                        raise ValueError("编辑标签不在当前标签字典中。")
                    restore_id = parameters.get("restore_task_id")
                    if restore_id:
                        restore = self.tasks.get(restore_id)
                        if (not restore or restore["case_id"] != case_id or restore["status"] != "SUCCESS"
                                or restore["kind"] not in {"segmentation", "mask-edit"}):
                            raise ValueError("恢复版本必须是本病例的成功掩膜版本。")
            if kind == "segmentation" and parameters["method"] in {"liver-ai", "organs-ai"} and case["geometry"]["modality"] != "CT":
                raise ValueError("AI 仅接受 CT/HU 影像。")
            task_id = str(uuid4())
            task = {
                "task_id": task_id, "case_id": case_id, "kind": kind,
                "status": "PENDING", "parameters": parameters,
                "source_task_id": source_task_id, "created_at": utc_now(),
                "target_label_id": target_label_id,
                "started_at": None, "finished_at": None, "error": None, "result": None,
            }
            self._save_task(task)
            self.tasks[task_id] = task
            case["active_task_id"] = task_id
            case["latest_task_id"] = task_id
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
            elif task["kind"] == "mask-edit":
                restore_id = task["parameters"].get("restore_task_id")
                result = edit_case(
                    self.task_dir(task["source_task_id"]) / "result", output,
                    task["parameters"],
                    restore_dir=self.task_dir(restore_id) / "result" if restore_id else None,
                )
            elif task["kind"] == "mesh-edit":
                parent = self.get_task(task["parameters"]["source_model_task_id"])
                result = edit_model_case(self.task_dir(parent["task_id"]) / "result", output,
                                         task["parameters"], parent=parent, task_id=task_id)
            elif task["kind"] in {"centerline", "tissues"}:
                source_task = self.get_task(task["source_task_id"])
                result = analyze_case(self.task_dir(task["source_task_id"]) / "result", output,
                                      task["kind"], task["parameters"], case_id=task["case_id"], source_result=source_task["result"],
                                      case_info={"anon_code": task["case_id"], "modality": case["geometry"]["modality"],
                                                 "provenance": case.get("provenance", {}),
                                                 "mask_volume_sha256": source_task["result"].get("mask_volume_sha256"),
                                                 "manually_edited": source_task["result"].get("manually_edited", False),
                                                 "research_model": source_task["result"].get("model") if source_task["result"].get("research_only") else None})
            else:
                source_task = self.get_task(task["source_task_id"])
                label_id = task["target_label_id"]
                target = next(target for target in source_task["result"].get("targets", [source_task["result"]["target"]])
                              if target["label_id"] == label_id)
                parameters = {key: value for key, value in task["parameters"].items() if key not in {"label_id", "source_task_id"}}
                result = reconstruct_case(
                    self.task_dir(source_task["task_id"]) / "result/mask.nii.gz", output,
                    parameters, label_id=label_id,
                    case_info={"anon_code": task["case_id"], "modality": case["geometry"]["modality"],
                               "body_part": target["name"], "source_task_id": task["source_task_id"],
                               "reconstruction_task_id": task_id, "provenance": case.get("provenance", {}),
                               "mask_volume_sha256": source_task["result"].get("mask_volume_sha256"),
                               "research_only": source_task["result"].get("research_only", False),
                               "label_scope": source_task["result"].get("label_scope"),
                               "research_model": source_task["result"].get("model") if source_task["result"].get("research_only") else None,
                               "manually_edited": source_task["result"].get("manually_edited", False)},
                    source_volume_mm3=target["volume_mm3"],
                )
            result["downloads"] = {name: f"/api/tasks/{task_id}/files/{name}" for name in result["files"]}
            with self.lock:
                task.update(status="SUCCESS", result=result, finished_at=utc_now())
                self._save_task(task)
                pointer = {"mask-edit": "segmentation", "mesh-edit": "reconstruction"}.get(task["kind"], task["kind"])
                self.cases[task["case_id"]][f"{pointer}_task_id"] = task_id
                if task["kind"] in {"mask-edit", "segmentation"}:
                    self.cases[task["case_id"]]["reconstruction_task_id"] = None
                    self.cases[task["case_id"]]["centerline_task_id"] = None
                    self.cases[task["case_id"]]["tissues_task_id"] = None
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
