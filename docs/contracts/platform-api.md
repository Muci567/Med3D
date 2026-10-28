# 平台 HTTP 契约 v1（2026-10-28）

服务前缀 `/api`。代码放在 `api/v1/`，实际 URL 使用成员三原有 `/api` 前缀。交互式 Schema 见运行服务的 `/docs`。当前只面向本机单用户，不含鉴权。

## 病例与上传

- `GET /health`：服务健康，不宣称 AI 权重或 GPU 已就绪。
- `GET /capabilities`：方法列表及默认肝脏 AI 包/缓存准备状态。
- `POST /cases`：multipart，`files`、`upload_type=nifti|dicom`、`modality=CT|MR|UNKNOWN`、可选 `series_uid`。NIfTI 必须单文件；每次创建 UUID 病例，成功 201。DICOM 校验和空间/HU 读取复用成员一模块。
- `GET /cases`：`{"cases": [...]}`，按创建时间倒序。
- `GET /cases/{case_id}`：病例、源几何与当前/最近任务引用。
- `GET /cases/{case_id}/preview`：`z` 为源网格索引，0 起；`overlay` 默认 true，`window_center=40`、`window_width=400`。返回 PNG，保持源 X/Y 物理纵横比；叠加掩膜时检查相同网格。超出实际 Z 范围为 422。

病例响应含 `case_id`、`display_name`、`created_at`、`geometry`、`active_task_id`、`latest_task_id`、`segmentation_task_id`、`reconstruction_task_id`。`geometry` 使用 `ImageVolume.metadata()` 的 xyz/RAS/mm、affine、spacing 和 shape。DICOM 不从上传表单覆盖源模态，不在响应导出患者姓名/ID。

## 创建分割和重建任务

`POST /cases/{case_id}/segment`：JSON 请求，例如：

```json
{"method":"threshold","lower":300,"upper":3000,"label_id":1,"label_name":"bone"}
```

或 `{"method":"liver-ai","device":"cpu"}`；区域增长使用 `method=region-grow`、有限阈值和至少一个 `seeds_ras_mm` 三元组。通用后处理为 `keep_components`（null 保留全部）和 `fill_holes`。AI 固定标签 1/liver，不接受阈值和种子，不做静默算法替换。请求字段严格校验，未知算法或多余字段为 422。

`POST /cases/{case_id}/reconstruct`：JSON 请求，例如：

```json
{"smoothing_iterations":10,"mid_faces":300000,"low_faces":100000}
```

只接受当前成功的分割结果，标签编号由该分割提供，调用成员二 `run_reconstruction`。`low_faces <= mid_faces`，平台面数上限允许 100..2000000。无分割或同病例已有活动任务返回 409。

创建任务成功返回 202 和任务对象。创建分割解除旧分割/重建当前关联；创建重建解除旧重建当前关联，保留历史任务。运行输出在独立任务目录，允许失败重试且不覆盖已发布文件。

## 状态、错误和下载

`GET /tasks/{task_id}` 返回 `task_id`、`case_id`、`kind`、`status`、`parameters`、`source_task_id`、创建/开始/结束时间、`error` 和 `result`。

状态只有 `PENDING → RUNNING → SUCCESS|FAILED`。任务取消尚未实现。中断进程重启后活动任务为 `FAILED`，错误码 `WORKER_RESTARTED`。算法输入或质量失败为 `INVALID_INPUT`，缺包/权重错误为 `MODEL_NOT_AVAILABLE`，其他服务故障为 `SERVICE_ERROR`；完整说明在 `error.message`。算法运行错误通过任务对象返回，不将失败伪装成 HTTP 创建任务失败。

成功分割 `result` 含 `method`、`target`（标签、体素数、mm³/mL）、`geometry`、`model`、`preview_z`、`files`、`downloads`。`preview_z` 是目标截面最大的源网格 Z 层，方便默认看到掩膜；模型字段保存成员一提供的适配器、权重哈希和版本。成功重建含 `manifest`（成员二 v1.1 字段）、`files`、`downloads`。

`downloads` 为 `文件名 → /api/tasks/{task_id}/files/{文件名}`，前端直接使用。`GET /tasks/{task_id}/files/{filename}` 只允许成功任务登记的文件，非成功任务为 409，未知文件/任务为 404。STL/JSON/Word 路径从清单解析，不拼接共享全局 `model_mid.stl`。`quality_check.details` 中 null 和 `unchecked` 必须显示为未检查，禁止写死“法向/流形/自相交全部通过”。

上传类型、几何或内容错误为 422，上传内容超过 2 GiB 为 413；未知病例为 404。旧的无病例全局 `/upload`、`/segment`、`/download_stl` 等原型路由已由本契约替代，Vue 已同步迁移。
