# 平台 HTTP 契约 v1（2026-10-29）

服务前缀 `/api`。代码放在 `api/v1/`，实际 URL 使用成员三原有 `/api` 前缀。交互式 Schema 见运行服务的 `/docs`。当前只面向本机单用户，不含鉴权。

## 病例与上传

- `GET /health`：服务健康，不宣称 AI 权重或 GPU 已就绪。
- `GET /capabilities`：方法列表、`ai_targets` 注册标签、`liver_ai_ready`/`organs_ai_ready` 包和缓存准备状态；不保证当前空闲内存足够推理。
- `POST /cases`：multipart，`files`、`upload_type=nifti|dicom`、`modality=CT|MR|UNKNOWN`、可选 `series_uid`。来源字段为 `source_kind=unverified|public|synthetic`（默认待核实）、`source_name`、`source_url`、`source_license`；公开来源须填名称和 HTTP(S) 链接。记录为用户声明，不能仅根据文件名自动认证为真实影像。NIfTI 必须单文件；每次创建 UUID 病例，成功 201。DICOM 校验和空间/HU 读取复用成员一模块。
- `GET /cases`：`{"cases": [...]}`，按创建时间倒序。
- `GET /cases/{case_id}`：病例、源几何与当前/最近任务引用。
- `GET /cases/{case_id}/preview`：`z` 为源网格索引，0 起；`overlay` 默认 true，`window_center=40`、`window_width=400`，可选 `label_id` 指定当前字典中的目标。网页始终传 `run=当前掩膜任务 UUID`；无掩膜时传空字符串。该值与当前指针不一致时返回 409，禁止旧页面获得新掩膜的叠加图；省略 `run` 的旧客户端仍读取当前版本。返回 PNG，保持源 X/Y 物理纵横比；叠加掩膜时检查相同网格。超出实际 Z 范围为 422。
- `GET /cases/{case_id}/mpr`：`plane=axial|coronal|sagittal`，`index` 为对应源轴索引（省略时取中间层），其余窗口、叠加、标签和 `run` 参数与普通预览一致。返回按源 affine/spacing 保持物理纵横比的 PNG，用于四视窗中的冠状面和矢状面阅片；超出对应轴范围为 422。

病例响应含 `case_id`、`display_name`、`created_at`、`geometry`、`active_task_id`、`latest_task_id`、`segmentation_task_id`、`reconstruction_task_id`。`geometry` 使用 `ImageVolume.metadata()` 的 xyz/RAS/mm、affine、spacing 和 shape。DICOM 不从上传表单覆盖源模态，不在响应导出患者姓名/ID。

## 创建分割和重建任务

`POST /cases/{case_id}/segment`：JSON 请求，例如：

```json
{"method":"threshold","lower":300,"upper":3000,"label_id":1,"label_name":"bone"}
```

或 `{"method":"liver-ai","device":"cpu"}`；多器官使用 `{"method":"organs-ai","ai_targets":["liver","kidney_left","kidney_right"],"device":"cpu"}`。已扩展为 58 个注册目标，原肝脏、左右肾、左右髋骨、左右股骨标签 1..7 保持兼容，完整字典读取 `/capabilities`；注册不代表每个部位已通过独立精度验证。省略 `ai_targets` 默认左右肾，显式空列表或未知/重复目标为 422。区域增长使用 `method=region-grow`、有限阈值和至少一个 `seeds_ras_mm` 三元组，并可传 `exclude_seeds_ras_mm`、`connectivity`（1/2/3 对应 6/18/26 邻域）和有限正数 `max_volume_mm3`。这些参数会原样写入任务参数与 `run.json`，坐标始终是源影像 RAS/mm；阈值分割和 AI 拒绝区域增长参数。通用后处理为 `keep_components`（null 保留全部）和 `fill_holes`，多器官 AI 拒绝统一删域/填洞。AI 不接受阈值和种子，不做静默算法替换。请求字段严格校验，未知算法或多余字段为 422。

`POST /cases/{case_id}/reconstruct`：JSON 请求，例如：

```json
{"source_task_id":"当前成功掩膜的 UUID","label_id":2,"smoothing_iterations":10,"mid_faces":300000,"low_faces":100000}
```

只接受当前成功的分割/修正结果；`source_task_id` 可省略，但网页始终传入以拒绝过期操作。`label_id` 可省略，默认主标签；空标签或未注册标签返回 409。调用成员二 `run_reconstruction`，保留完整 affine。`low_faces <= mid_faces`，平台面数上限允许 100..2000000。无分割、源版本过期或同病例已有活动任务返回 409。

创建任务成功返回 202 和任务对象。重新分割/编辑失败保留原成功掩膜和模型，成功后切换掩膜并解除旧模型当前关联；重建成功后才替换旧模型，失败保留原模型。历史任务和文件保留。运行输出在独立任务目录，允许失败重试且不覆盖已发布文件。重建默认平滑为 0。

## 掩膜编辑与版本

- `GET /cases/{case_id}/versions`：`{"versions":[...]}`，列出成功分割及编辑任务，含任务编号、方法、来源和 lineage，按创建时间倒序。
- `POST /cases/{case_id}/mask-edits`：返回 202。必须传 `source_task_id`，并在 `operations` 与 `restore_task_id` 中二选一。来源过期返回 409；恢复限本病例成功版本，底层另校验共同根版本。

```json
{
  "source_task_id": "当前成功掩膜的 UUID",
  "operations": [{"op":"erase","label_id":2,"points_ras_mm":[[10,20,30]],"radius_mm":1.5,"slice_axis":2,"overwrite":false}]
}
```

坐标必须来自当前影像完整 affine，示例数值不可直接用于其他病例。`brush/erase` 接受物理笔划和半径；`fill` 改用 `seed_ras_mm`，禁止传笔划/半径。网页编辑原网格单 Z 层，非标准轴位 MPR。保护其他标签，平台仅接受 `overwrite=false`；每操作默认变化上限 100000 mm³。最多 50 个操作、每笔 2000 点。恢复另存新版本，不覆盖旧目录。空标签可保存，但不能重建。

成功分割/编辑结果增加 `targets`、`original_method`、`run_id`、`lineage`、`manually_edited`、`changed_voxels`、内容哈希、`quality` 和 `preview_z_by_label`（字符串标签编号到源 Z 层），供按器官浏览和追溯。

`GET /tasks/{task_id}` 对成功分割/编辑另提供 `result.segmentation_parameters`：沿同病例成功任务来源链找到原分割请求，完整恢复 AI 部位、阈值、种子、标签和后处理参数。兼容已有编辑/恢复任务，不改写历史 `task.json` 或结果文件。页面切换病例、掩膜版本、器官或 Z 层时清空笔划撤销/重做记录，保存前再次核对笔划上下文。预览加载取消过期请求；版本冲突或页面重新获得焦点时发现分割已变化，会隐藏旧模型并要求刷新，未保存笔划不会自动重放到新版本。

## 截图报告与失败观察

`POST /tasks/{task_id}/report` 接受 `{"screenshot_base64":"data:image/png;base64,..."}`，返回 Word 字节。仅接受当前成功重建、相同当前掩膜且无活动任务，否则 409。PNG 解码不超过 6 MiB、各边不超过 4096；格式错误返回 422。临时生成补充报告，不改写已发布基础报告；含病例、源任务、掩膜哈希、真实参数及质检边界。截图只是浏览器视图，不能作为医学真实性的独立证明。

`GET /tasks/{task_id}/surface-preview` 仅接受 `MESH_QUALITY_FAILED` 的失败重建（兼容旧错误前缀），绑定该任务原始分割/编辑源及标签；返回 RAS/mm 表面、质量原因、源哈希、`preview_only=true`、`export_allowed=false`。失败任务仍为 FAILED，不能下载合格 STL/报告。

## 状态、错误和下载

`GET /tasks/{task_id}` 返回 `task_id`、`case_id`、`kind`、`status`、`parameters`、`source_task_id`、创建/开始/结束时间、`error` 和 `result`。

状态只有 `PENDING → RUNNING → SUCCESS|FAILED`，`kind` 为 `segmentation/reconstruction/mask-edit/centerline/tissues/mesh-edit`。任务取消尚未实现。中断进程重启后活动任务为 `FAILED`，错误码 `WORKER_RESTARTED`。算法输入失败为 `INVALID_INPUT`，表面质量失败为 `MESH_QUALITY_FAILED`，缺包/权重错误为 `MODEL_NOT_AVAILABLE`，其他服务故障为 `SERVICE_ERROR`；完整说明在 `error.message`。算法运行错误通过任务对象返回，不将失败伪装成 HTTP 创建任务失败。

成功分割 `result` 含 `method`、`target`（标签、体素数、mm³/mL）、`geometry`、`model`、`preview_z`、`files`、`downloads`。`preview_z` 是目标截面最大的源网格 Z 层，方便默认看到掩膜；模型字段保存成员一提供的适配器、权重哈希和版本。成功重建含 `manifest`（成员二 v1.1 字段）、`files`、`downloads`。

`downloads` 为 `文件名 → /api/tasks/{task_id}/files/{文件名}`，前端直接使用。`GET /tasks/{task_id}/files/{filename}` 只允许成功任务登记的文件，非成功任务为 409，未知文件/任务为 404。STL/JSON/Word 路径从清单解析，不拼接共享全局 `model_mid.stl`。`quality_check.details` 中 null 和 `unchecked` 必须显示为未检查，禁止写死“法向/流形/自相交全部通过”。

上传类型、几何或内容错误为 422，上传内容超过 2 GiB 为 413；未知病例为 404。旧的无病例全局 `/upload`、`/segment`、`/download_stl` 等原型路由已由本契约替代，Vue 已同步迁移。

## 2026-11-04 多组织、中心线和模型编辑整合

- `POST /cases/{case_id}/tissues`：`source_task_id` 必填，`label_ids` 可选（默认当前非空语义标签），返回 202。将已有标签分别保存为独立 NIfTI、三档 STL、原始表面、报告及质检清单，不改变源掩膜或原模型。整批成功后设置 `tissues_task_id`，结果含 `manifest/files/downloads`。不通过连通域数量推断解剖名称。
- `POST /cases/{case_id}/centerline`：`source_task_id/label_id` 必填，`keep_components` 可选正整数，返回 202。结果 `analysis` 含 RAS/mm 点、26 邻域图、有序分支、端点、分叉点、图总长与距离估计半径。研究标记和标签范围透传到 JSON，不宣称临床管径验证。
- 掩膜编辑支持 `op=components`，参数为原标签编号、可选 `keep_components/min_volume_mm3`，以 26 邻域按体积排序筛选。保留原标签和其他组织；经相同 dry-run、改变体积上限、版本记录和恢复链路。该操作作用于整个三维标签。网页使用明确数量，不使用“肺叶 5 个、肋骨 24 个”等数量预设来冒充器官识别。
- `GET /tasks/{task_id}/topology`：成功重建/模型编辑的默认档顶点与面，保持 RAS/mm，可用于局部模型索引选择。
- `POST /cases/{case_id}/mesh-edits`：`source_task_id/source_model_task_id` 均必填；`vertex_indices/translation_ras_mm` 或 `face_indices/remove_faces`、可选 `merge_tolerance`。提交202，另存模型并重新质检、STL 读回，失败保留原模型。坐标合并按小数位量化近似，不是严格欧氏距离焊接。成功模型只有经过读回的 MID，不伪造其他 LOD；清单和报告说明掩膜未变，不能当成分割修正。截图报告接受当前成功的编辑模型。

三种分析/编辑均校验当前病例来源、串行计算、过期版本409和失败成果不可下载。更新掩膜后解除旧 `centerline_task_id/tissues_task_id`，历史文件保留。下载 `files/{filename:path}` 允许登记的组织子路径，仍严格要求清单白名单。HTTP 成功响应沿用病例任务契约，不混入全局状态的 `code/message/data` 包装。

版本树只读展示依赖关系，恢复另存；不提供可能误删被引用版本的删除入口。旧主分支的全局 `/multi-organ`、`/centerline`、`/mask/polygon`、`/mesh/edit` 原型接口已统一为以上病例接口，测试和网页同步迁移。
