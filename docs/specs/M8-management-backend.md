> **模块重编号**：原 **M9b 管理后端** 重编号为 **M8**。新增插件管理 API 与 plugin 表。

# M9b · 行为树管理系统后端 Spec

> 依据契约 `docs/contract.md` §12.2-M9b（功能）、§12.3（引擎内嵌形态）、§12.4（前端执行报告轮询）、§12.5（清晰度校验位置）、§4.4（清晰度校验）。
>
> **实现状态：全部功能已实现并通过测试 ✅（openops change `m9b-management-backend`）**

## 1. 概述

AutoBranch 的后端服务：行为树文档 CRUD API、清晰度校验（复用 M2）、执行触发与状态查询（内嵌引擎 M7）、报告/截图存储与提供。**引擎作为 Python 库内嵌于同一进程（§12.3），无进程间通信。依赖 M2 + M7 + M8。**

实现位置：`autobranch/server/`（FastAPI 应用、routers、schemas、services、models、db）。

## 2. 功能范围

| 功能 | 说明 | 契约依据 | 状态 |
|---|---|---|---|
| 行为树文档 CRUD API | 存储/管理行为树文档 | §12.2-M9b | ✅ `routers/trees.py` + `services/trees.py` |
| 清晰度校验 | 保存时校验（复用 M2 解析器），执行前再校验；**注入共享插件注册表**校验 FunctionCall 的 `function` 存在性与 `args` 参数对齐（函数不存在 / 参数不匹配 / 引用 LLM-only 函数 → 保存 422 拒绝） | §12.5/§4.4 | ✅ `services/validation.py`（单一入口，两处复用） |
| 执行触发 | 调引擎.run（M7，异步后台执行） | §12.4 | ✅ `routers/trees.py` + `services/runs.py` |
| 执行状态查询 API | 返回进度/当前节点/已完成报告/截图（供前端轮询） | §12.4 | ✅ `GET /api/runs/{id}/state` |
| 截图/报告存储与提供 | 持久化报告与截图，HTTP 提供 | §12.4 | ✅ `services/reports.py` + `routers/reports.py` |
| 引擎内嵌 | 与 M7 同一进程，共享内存 | §12.3 | ✅ `services/engine.py`（`EmbeddedEngineService`） |

## 3. 数据依赖

### 3.1 输入
- **行为树文档**（来自 M9a）：存储/校验/执行
- **引擎能力**（来自 M7）：`engine.run()`、执行状态查询
- **解析器**（来自 M2）：保存时校验

### 3.2 输出
- **API 响应**：CRUD 结果、校验报告、执行状态、报告/截图
- **持久化数据**：文档库（SQLite `data/autobranch.db`）、报告文件（`data/reports/`）

## 4. 单元间依赖

- **依赖**：
  - M2（行为树解析器）— 清晰度校验
  - M7（编排器/引擎）— 执行触发、状态查询
  - M8（报告机制）— 报告/截图提供
- **被依赖**：
  - M9a（前端 UI）— 全部 API 消费

## 5. 接口契约（全部已实现）

### 5.1 行为树管理 API

```
GET    /api/trees              # 列表（200，含 status；?published_only=true 仅正式版）
POST   /api/trees              # 直接创建（201，草稿；body: name/content/description?；导入用）
POST   /api/trees/drafts       # 新建草稿（201，临时名 + 空树）
GET    /api/trees/by-name/{name}  # 按文档名查（仅 published；ref 参数加载）
GET    /api/trees/{id}         # 查看（200，含 status/content）
PUT    /api/trees/{id}         # 整文档更新（200，转草稿；兼容旧 API）
POST   /api/trees/{id}/commands # 命令式编辑（add_node/delete_node/update_node/update_doc/set_slot/detach_slot；返回完整文档）
POST   /api/trees/{id}/save    # 保存发布（校验 + 改名/描述 + status=published；失败 422 保持 draft）
DELETE /api/trees/{id}         # 删除（204；草稿/正式版同一记录；保留执行历史，run.tree_id 置空）
POST   /api/trees/{id}/check   # 清晰度校验（200，CheckReport：ok + issues 错误清单，不落库）
```

- 错误：资源不存在 404、重名 409、参数/文档校验失败 422（detail 为 CheckReport 错误清单）。
- **草稿/正式**：同一棵树只有一份文档；对 published 的任何编辑立即转 draft；draft 不可执行（409），仅 published 可作为 ref 目标。
- 422 detail 结构：`[{"code", "message", "rule", "loc"}, ...]`（可读、可定位，对齐 §4.4 八类）。

### 5.2 执行 API（执行实例化，Change A）

```
POST   /api/runs                      # 统一创建执行（body {tree_id, inputs?}；仅 published；202 → {"run_id": n}）
POST   /api/trees/{id}/run            # 触发执行（等价入口；仅 published；异步 202 → {"run_id": n}；可选 body {"inputs": {...}}）
GET    /api/runs                      # 执行实例列表（RunOut：快照树名/状态/来源/入参/耗时/指纹/进度；?schedule_id= 过滤）
GET    /api/runs/{run_id}             # 实例详情（含 content_snapshot + 关联调度摘要，供查看快照/来源）
POST   /api/runs/{run_id}/retry       # 按快照重试（复制原实例快照+入参新建 Run，202 → run_id）
DELETE /api/runs/{run_id}             # 删除执行实例（204，清理报告目录）
GET    /api/runs/{run_id}/state       # 轮询执行状态（ExecStateOut）
GET    /api/runs/{run_id}/report      # 执行报告（进行中 200 JSON {"status":"running"}，结束 text/markdown）
GET    /api/runs/{run_id}/trace       # 回溯报告（同上；OpenAPI 同时声明 application/json 与 text/markdown）
GET    /api/reports/{path}            # 截图/报告文件（白名单防目录穿越）
GET    /api/types                     # 类型信息（TypeInfoOut：token/constructible/owner/custom/description；含插件自定义类型）
```

- **行为树描述**：`trees.description` 为可选的自由文本元数据（不进入 YAML 内容）；`TreeCreate` / `TreeUpdate` / `TreeSaveIn` 均可携带 `description`，`TreeOut` / `TreeDetailOut` 返回该字段。旧库启动时自动补列。
- **插件自定义类型暴露**：`GET /api/plugins` / manifest 的 `custom_types` 返回 `{token, class_name, description, constructible=false}`；`GET /api/types` 返回全部核心与插件类型（`owner`/`custom` 标识来源）。
- 执行前校验（§12.5）：触发 `run` 前复用 M2 校验，失败 422 且不产生 run_id；同时校验**入参**（`validate_run_inputs`）：声明含不可由文本构造类型（仅 `page_ref`）→ 422（该树仅支持 ref 调用）；未声明入参 / 类型不匹配 / 缺少声明的必填入参 → 422。`array`/`object` 入参可由 JSON 数组/对象文本构造，`generics` 原样接收。统一入口 `POST /api/runs` 与树入口共用 `RunService.start_tree` 的归一化/校验/快照逻辑。以树名（name）作为 doc_id 校验（`validate_document(tree.content, tree.name)`），帧 doc_id 取解析出的树名。
- **执行实例快照**：触发时刻冻结 `content_snapshot`（行为树 yaml 全文）/ `tree_name_snapshot` / `tree_content_hash`（执行结构指纹）/ `inputs`（原始入参）。执行与重试一律基于快照，不读实时树内容；树被删除后历史实例仍可回看/重试（自包含）。
- **执行来源（M10）**：`RunService.start(..., source="manual"|"schedule"|"dependency", schedule_id=...)`；`runs` 保存来源，`GET /api/runs?schedule_id=&source=` 过滤；详情返回 `schedule` 摘要（规则名/调度方式）；`RunService.set_on_run_complete(callback)` 在执行终态通知 M10 调度引擎。
- **队列调度**：去掉 D8 同树并发 409 去重，改为**全局并发上限（`max_concurrent_runs`，默认 3）+ FIFO 队列**——`pending` 即排队中（列表显示序号）；`start` 与每次执行结束触发 `_drain()`，先置 running 占位再提交到 `ThreadPoolExecutor(max_workers=N)`；重启恢复沿用 `mark_interrupted`（pending/running → interrupted）。
- `GET /api/reports/{path}`：`resolve()` 做 `is_relative_to(REPORT_ROOT)` 白名单，越界 400、不存在 404；`.md`→`text/markdown`、`.png`→`image/png`。

### 5.3 执行流程（§12.4，实例化）

```
① 前端 POST /run（可选 inputs）→ 冻结快照+入参 → 建 Run(pending) → 202 run_id → _drain() 调度
② 调度器（线程池，上限 N）：并发未满取最早 pending → 置 running → execute_async 从快照执行（内嵌 M7）
   → 落终态（status/failure_reason/outputs/report_path）→ 再调度下一个
③ 前端每 1 秒轮询 GET /state（进行中读引擎内存快照，结束读终态）；执行列表轮询 GET /runs
④ 执行完毕 → GET /report + /trace 展示完整报告；GET /runs/{id} 取快照/完整出参
```

- **进程重启恢复**：应用启动时扫描 running/pending 记录置 failure（`failure_reason="interrupted"`），终态仍可查询。
- **执行配置**：`AutoBranchConfig.load()` 统一加载（§6.3），经 `to_run_config()` 构建 `RunConfig`（report_dir 指向 `data/reports/` 绝对路径）；真实引擎按 e2e 装配注入 M5 `EngineFunctions`（MockFiller 语义图）+ 可选 M0 `LLMConfig`（api_key 可直接写入配置文件 `llm.api_key`，或经 `AUTOBRANCH_LLM_API_KEY` 注入，环境变量优先）。
- **文档库（跨文档引用）**：`services/doclib.py::DbResolver` 按文档名从 DB 加载 `Tree.content` → `DocumentSource`，实现 M2 `RefResolver`；校验/执行装配经它解析 `ref`（替换旧空 `MappingResolver`，保证生产环境跨文档引用可解析）。

### 5.3.1 经验回灌（Change C，已实现）

- **采集**：整树成功（`_finalize` 置 success）时，经 `engine.get_exec_state` 取含 `llm_trace` 的节点报告，对每个 Action/Condition 成功叶子**蒸馏一条经验**入库 `experiences`（`tree_content_hash` + `inputs_norm`（归一化入参 JSON）+ `node_desc`（替换 Param 后的 description）三钥匙 + `tool_calls` + `decision`）。整树失败不采集；删执行实例级联删其经验（FK CASCADE）。
- **蒸馏**：只保留成功调用序列（function + 关键参数 + 结果摘要截断）+ 最终决策；**去 ref 化**（ref 编号 / scope / dom_path 坐标等运行时标识不进入经验），剔除推理文本/失败尝试/截图/时间戳。
- **匹配与注入**：`RunService` 构建查询闭包（绑定 run 的 hash + 归一化入参），经 `EngineService.run(experience_lookup=...)` → `RunConfig` → `LeafContext` 注入；叶子在 `Param` 替换后按 `node_desc` 查最近一条（`ORDER BY created_at DESC LIMIT 1`）渲染参考段（含"仅供参考，以当前语义图为准"声明）。
- **老化与配置**：采集后按匹配组（hash + inputs_norm + node_desc）只保留最近 N 条（`experience_retention`，默认 5）；`experience_feedback`（默认开）关闭时既不采集也不注入。二者入 `autobranch.config.json`。

### 5.4 数据契约

```python
# 输出（M8 ExecState 对齐 §12.4，附 failure_reason）
@dataclass
class ExecStateOut:
    run_id: str
    status: Literal["pending", "running", "success", "failure"]  # 与 RunOut.status 对齐
    progress: float          # 0.0~1.0
    current_node: NodeInfo | None
    completed: list[NodeReportOut]
    finished: bool
    failure_reason: str | None
    variables: list[dict]    # blackboard 变量快照 [{path, type, value}]（§5.3 扩展，供前端变量黑板）
```

- **DB 并发**：SQLite 启用 WAL/busy_timeout，连接池扩大；文档库会话不可用返回 503，不降级为空 resolver。
- **执行 watchdog**：`run.max_run_seconds`（默认 7200）超时 running 置 failure；启动 `mark_interrupted` 清理 pending/running 遗留实例。
- **出参完整存储**：`runs.outputs` 经 `_json_safe_type` 递归转换（保留 dict/list，`PageRef`→`{page_id,url}`，其他对象→`str`），**不截断**；最终出参完整返回。
- **变量 JSON 安全**：`variables[].value` 在响应前经 `_json_safe_output` 序列化（标量原样、`PageRef`→`{page_id,url}`、其他对象→`str` 截断），并返回 `truncated`/`full_length`，避免 `SSHConnection` 等 generics 变量导致 `/state` 500。
- `completed` 元素字段：node_type/node_desc/result/timestamp/action_call/condition_result/page_url/screenshot_path/node_id/parallel（并行标签；LLM 推理数据在 trace 报告中提供，不在轮询负载内）。
- **数据模型**（`models/`，database-rules §2/§3）：
  - `trees`：id、name(unique)、content(Text)、group_id(FK→tree_groups.id)、created_at/updated_at
  - `tree_groups`：id、name(unique)、is_default、created_at/updated_at；初始化保证默认分组存在，旧库迁移所有 trees 到默认分组
  - `trees`：id、name(唯一)、content(yaml)、status(draft/published，默认 published)、created_at/updated_at
  - `runs`（执行实例，Change A 快照化）：id、tree_id(FK→trees.id **ON DELETE SET NULL，可空**——删除树保留历史)、status(CheckConstraint pending/running/success/failure)、failure_reason、report_path(相对路径)、`content_snapshot`(Text，触发时刻冻结树内容)、`tree_name_snapshot`、`tree_content_hash`(执行结构指纹，index)、`inputs`(JSON)、`outputs`(JSON，可空)、`source`(manual/schedule/dependency)、`schedule_id`(可空，index)、created_at/updated_at
  - SQLite 开启 `PRAGMA foreign_keys=ON` 使级联/SET NULL 生效；报告/截图文件落盘 `data/reports/<run_id>/`，库中只存相对路径（database-rules §6）。
  - **时间统一**：`created_at`/`updated_at` 按项目 `timezone`（默认 `Asia/Shanghai`）写入本地 naive 时间；旧库 UTC 审计列启动时一次性迁移（`PRAGMA user_version=1`），不重复转换。
  - **执行结构指纹**（`parser/snapshot.py::compute_tree_content_hash`）：只由节点图 + 节点内容 + 执行配置派生（剔除树名/节点名/入参/出参声明，`sort_keys` 规范化、列表顺序保留）；同指纹 + 同入参 + 外部条件不变 ⇒ 执行结果理论相同。
  - `experiences`（经验回灌，Change C）：id、run_id(FK→runs.id ON DELETE CASCADE)、tree_content_hash、inputs_norm、node_desc、node_type、tool_calls(JSON)、decision、created_at/updated_at；匹配组索引 `(tree_content_hash, inputs_norm, node_desc)`。
  - **迁移**：`scripts/migrate_runs_snapshot.py`（幂等：新列 ALTER ADD + tree_id 约束表重建），开发期一次性迁移（database-rules §5）；`experiences` 为新表由 `create_all` 自动创建。M10 在 `configure_database` 中对旧库 `runs` 做 `source/schedule_id` 轻量补列 + 索引，不重建数据库。

### 5.5 M10 调度集成

- `SchedulerEngine` 在 FastAPI lifespan 启动/停止；每条调度触发最终调用 `RunService.start(source="schedule"/"dependency")`。
- `schedule_rules` 表由 M10 管理；删除行为树级联删除规则。
- 调度 API 见 `docs/specs/M10-scheduler.md` §5。

## 6. 验收标准（全部达成 ✅）

- [x] 行为树文档 CRUD 完整可用（列表/创建/查看/修改/删除）
- [x] 保存时校验：非法文档返回清晰校验报告，执行前再校验
- [x] 执行触发异步运行，返回 run_id
- [x] 执行状态轮询接口正确：进度/当前节点/已完成报告实时更新
- [x] 报告/截图可存储并可经 HTTP 提供
- [x] 引擎内嵌：同一进程调用 M7，无序列化传输
- [x] mock M7 下可独立测试 API 与文档管理

## 7. 测试策略（全部已实施 ✅）

- **mock M7 执行测试**：`tests/server/test_runs_api.py`（触发/轮询/并发/重启恢复）+ `test_engine_service.py`（mock 可编程推进）
- **CRUD 测试**：`tests/server/test_trees_api.py`（增删改查 + 持久化）+ `test_models.py`
- **校验测试**：`tests/server/test_validation.py`（复用 M2，§4.4 用例矩阵）
- **报告服务测试**：`tests/server/test_reports_api.py`（存储/HTTP 提供/路径穿越防护）
- **集成测试**（`pytest.mark.integration`）：`tests/server/test_integration.py`（内嵌真实引擎 + mock 浏览器/叶子，端到端）
- **独立性**：mock 引擎（M7）后可独立验收，不依赖 M9a ✅
- 测试统计：`tests/server/` 共 78 用例；全库 `pytest` 724 passed / 3 skipped（无回归）。
- **实机验收**：`uvicorn autobranch.server.main:app --reload` 启动，HTTP 请求验证 health/CRUD/check/run/state/report/trace/reports 全部可用。

## 8. 运行方式

```bash
conda run -n autobranch --no-capture-output python -m uvicorn autobranch.server.main:app --reload
# 可选环境变量：AUTOBRANCH_DB_PATH（默认 data/autobranch.db）、AUTOBRANCH_REPORT_DIR（默认 data/reports）
# 引擎真实执行需配置 api_key：AUTOBRANCH_LLM_API_KEY=sk-...（契约 §6.3）
```


## 8. 插件管理 API 与 plugin 表（能力插件化新增，已实现）

### 8.1 plugin 表

`plugins` 表字段：`name`（唯一，≤128，小写字母/数字/`_`/`-`）、`kind`（`builtin` | `custom`）、`description`、`functions`（JSON **用户可见函数全名**清单，如 `compute.add`；`@llm_function` 不计入）、`source`（仅 `custom` 存储；`builtin` 恒 NULL——源码在文件系统）、`config`（JSON 文本，插件配置）、`created_at` / `updated_at`（UTC）。启动扫描 `plugins/` 初始化 / 刷新 `builtin` 记录（只读）；自定义插件名不得与预置同名。

### 8.2 插件 API

```
GET    /api/plugins                列表（含 kind；?include_manifest=true 附带 frontend_manifest/config_schema）
GET    /api/plugins/{name}         详情（builtin 返回文件源码供只读查看）
POST   /api/plugins                新增（校验：语法+仅标准库+可加载 → 通过才落库+重载）
PUT    /api/plugins/{name}         更新（自定义；重载成功才落库）
GET/POST /api/tree-groups             分组列表/创建
PUT/DELETE /api/tree-groups/{id}      重命名/删除（默认分组受保护；删除时组内树移入默认分组）
PATCH /api/trees/{id}/group           移动行为树分组（不改状态）
DELETE /api/plugins/{name}         删除（扫描引用其函数的行为树并返回受影响树名；不修改文档，保留函数名以便重注册恢复）
POST   /api/plugins/check          校验（返回行号/列号/类型/约束 错误明细）
GET    /api/plugins/{name}/references  引用该插件函数的行为树名列表
GET    /api/plugins/{name}/manifest   插件前端清单 + 配置 schema
GET    /api/plugins/{name}/config     插件当前配置（持久化于 plugins.config）
PUT    /api/plugins/{name}/config     更新插件配置（应用后落库）
GET    /api/plugins/{name}/functions  插件全部函数详情（含 LLM-only/output_param/可见性）
GET    /api/functions              **用户可见**函数清单（跨插件聚合：full_name/plugin/name/description/returns/parameters，编辑器选择器用；LLM-only 不返回）
```

### 8.2b 插件模块化注册

- 应用启动时遍历已注册插件：先 `register_models(Base)`，再 `create_all`（幂等）创建插件表；再对重写 `register_routes` 的插件 `ensure_loaded` 并注册路由。
- 插件 API 前缀 `/api/plugins/{name}/`；插件表前缀 `plugin_{name}_`。
- 启动时加载 DB 中自定义插件源码，并应用其持久化配置。

### 8.3 自定义插件加载

源码存 DB，`compile + exec`（注入 `PluginBase` / `engine_function` / `llm_function` / `FunctionResult`）加载；仅用 Python 标准库（不 import 其他插件 / `common` / 三方库）；直接使用注入的名字（不 import `autobranch`）。


### 发布归一化完整性

保存/发布时先记录文档结构，归一化后 SHALL 校验 FunctionCall `function` 与用户显式 `returns` 接收名未被改写/丢失，否则返回 422。
