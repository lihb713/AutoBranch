# run-instances Specification

## Purpose

把行为树的"执行"建模为可管理的执行实例：保存执行时的行为树快照与入参，支持根级入参注入、出参返回、执行列表与轮询、FIFO 队列调度、按快照重试与历史自包含保留，并把"入参类型可否由文本构造"作为前端与后端的单点判定来源。

## Requirements

### Requirement: 执行实例与快照

系统 SHALL 把每次执行建模为**执行实例**，并在触发时刻冻结该实例的行为树内容快照（`content_snapshot`）、快照树名（`tree_name_snapshot`）、执行结构指纹（`tree_content_hash`）与归一化入参（`inputs`）。执行与重试 SHALL 一律基于该实例的快照，不读取实时树内容。

#### Scenario: 触发时冻结快照

- **WHEN** 用户触发一次执行
- **THEN** 执行实例保存触发时刻的行为树内容快照与入参

#### Scenario: 执行期间树被编辑不污染实例

- **WHEN** 行为树在实例排队中或执行中被用户编辑
- **THEN** 该实例仍按其触发时刻的快照内容执行，不受编辑影响

#### Scenario: 实例身份由指纹与入参共同判定

- **WHEN** 两个执行实例的执行结构指纹与归一化入参均相同
- **THEN** 二者视为同一实例身份（历史归属 / 经验回灌按此判定）

### Requirement: 执行结构指纹

系统 SHALL 为每个执行实例计算**执行结构指纹**（`tree_content_hash`）：仅由行为树节点图与节点内容派生——包含根指针、节点类型、叶子执行内容（Action/Condition 的 description / css_hint / set_targets）、结构槽位与控制字段、ref / FunctionCall 的 target/args/returns、结构边（节点引用）与执行配置；**排除**树名、文档级入参/出参声明与节点名称。指纹与入参、树名无关；相同指纹 + 相同入参 + 外部条件不变 ⇒ 执行结果理论相同。

#### Scenario: 改名不改变指纹

- **WHEN** 仅修改行为树名或节点名称，不改动节点图与节点内容
- **THEN** 执行结构指纹保持不变

#### Scenario: 修改节点内容改变指纹

- **WHEN** 增删改节点、节点内容或执行配置
- **THEN** 执行结构指纹随之改变

#### Scenario: 入参与出参变化不改变指纹

- **WHEN** 仅修改入参声明、出参声明或运行入参值
- **THEN** 执行结构指纹保持不变

### Requirement: 执行触发与根级入参

系统 SHALL 提供执行触发接口，接受**可选的根级入参值**：入参按文档 `inputs` 声明的类型校验并 coerce 后注入根帧；触发时校验行为树内容并把快照 + 入参冻结进执行实例；入参值 SHALL 随实例落库（供列表展示、重试复用与经验匹配）。

#### Scenario: 带根级入参执行

- **WHEN** 用户为声明了 `inputs` 的行为树提供入参值并触发执行
- **THEN** 入参按声明类型 coerce 后注入根帧，实例记录该入参

#### Scenario: 未声明入参的树执行

- **WHEN** 用户触发未声明 `inputs` 的行为树
- **THEN** 实例以空入参执行，不受入参校验约束

### Requirement: 不可构造入参禁直接执行

系统 SHALL 在触发直接执行时校验该树全部入参类型是否**可由文本构造**（str/int/float/bool/array/object/generics 可构造；仅 page_ref 不可构造，其中 array/object 要求 JSON 数组/对象文本）；含不可构造入参时 SHALL 拒绝直接执行（422 并说明原因），该树仅能经 `ref` 由其他树在运行期提供变量值调用。

#### Scenario: 含不可构造入参拒绝直接执行

- **WHEN** 用户对含 `page_ref` 入参的行为树触发直接执行
- **THEN** 系统返回 422 拒绝，提示"含不可序列化入参，仅支持 ref 调用"

#### Scenario: 全可构造入参允许直接执行

- **WHEN** 行为树的入参类型全部可构造（如 str/int/bool）
- **THEN** 系统允许直接执行并接收入参值

### Requirement: 类型可构造性单点派生

系统 SHALL 提供 `GET /api/types`，返回全部类型 token 与 `constructible`（可否由文本构造）标志，由后端类型系统单点派生；前端类型 token、入参表单与"执行"按钮约束 SHALL 全部从此接口派生，不硬编码白名单。

#### Scenario: 查询类型可构造性

- **WHEN** 前端请求 `GET /api/types`
- **THEN** 返回类型清单（str/int/float/bool/array/object/generics 可构造，page_ref 不可构造）与可构造标志

#### Scenario: 前端按可构造性渲染入参表单

- **WHEN** 行为树声明了入参
- **THEN** 前端仅对可构造类型渲染输入框，对含不可构造入参的树不渲染"执行"按钮

### Requirement: 执行列表

系统 SHALL 提供执行列表接口与页面，展示全部执行实例：状态（排队中/执行中/成功/失败）、树名（快照）、入参、开始时间/耗时、执行结构指纹；进行中与排队中的行 SHALL 支持轮询刷新。

#### Scenario: 列表展示全部实例

- **WHEN** 用户进入执行列表页
- **THEN** 页面按时间展示全部执行实例（含正在执行与历史记录），每行含状态、快照树名、入参与耗时

#### Scenario: 进行中实例轮询更新

- **WHEN** 列表存在进行中或排队中的实例
- **THEN** 前端轮询列表接口，状态与进度实时更新

### Requirement: 队列调度

系统 SHALL 以**全局并发上限 + FIFO 队列**调度执行：并发上限内直接执行，超上限的触发进入排队（`pending` 即排队中，列表显示排队序号）；任一执行结束后自动调度下一个排队实例；并发上限 SHALL 可配置（`max_concurrent_runs`，默认 3）。

#### Scenario: 超上限进入排队

- **WHEN** 并发已满（如已达上限 3）时用户再触发执行
- **THEN** 新实例进入排队状态，列表显示其排队序号，不直接开始执行

#### Scenario: 执行结束自动调度下一个

- **WHEN** 一个执行实例结束（成功/失败/中断）
- **THEN** 系统按 FIFO 顺序把最早排队的实例投入执行

#### Scenario: 并发上限可配置

- **WHEN** 用户在配置中调整 `max_concurrent_runs`
- **THEN** 系统按新上限调度并发执行

### Requirement: 按快照重试

系统 SHALL 允许对任一执行实例"重试"：新建一个执行实例，复制原实例的行为树内容快照与入参（执行当时的内容，而非树的最新版本）。

#### Scenario: 重试复用快照与入参

- **WHEN** 用户对某历史实例点击"重试"
- **THEN** 系统以该实例的原始快照与入参新建实例执行

### Requirement: 历史自包含保留

系统 SHALL 在删除行为树时**保留**其历史执行实例（原 tree_id 置空、以快照树名展示），历史实例仍可回看报告与重试；删除单个执行实例时 SHALL 清理其报告目录与派生的经验数据。

#### Scenario: 删除树保留历史

- **WHEN** 用户删除一棵行为树
- **THEN** 该树的历史执行实例仍保留，列表以快照树名展示，可回看与重试

#### Scenario: 删除实例清理派生数据

- **WHEN** 用户删除某个执行实例
- **THEN** 该实例的报告目录与派生数据被一并清理

### Requirement: 出参展示

系统 SHALL 在执行实例结束时返回其出参（按文档 `outputs` 声明读根帧输出）并随实例落库，报告页与执行列表 SHALL 展示该实例的出参值。

#### Scenario: 报告页展示出参

- **WHEN** 行为树运行结束且声明了 `outputs`
- **THEN** 执行报告页展示本次运行的出参值

#### Scenario: 未声明出参不展示

- **WHEN** 行为树未声明 `outputs`
- **THEN** 出参区不展示（不产生空输出）

### Requirement: 执行来源与调度过滤

系统 SHALL 在执行实例上记录来源 `source`（`manual` / `schedule` / `dependency`）与关联调度规则 `schedule_id`；手动触发为 `manual`，调度目标为 `schedule`，前置依赖为 `dependency`；重试保留原实例来源。`GET /api/runs?schedule_id={id}` SHALL 支持按调度规则过滤执行实例。

#### Scenario: 执行列表展示来源

- **WHEN** 用户查看执行列表
- **THEN** 每行展示来源徽章（手动/调度/依赖）

#### Scenario: 按调度规则过滤

- **WHEN** 用户请求 `GET /api/runs?schedule_id=3`
- **THEN** 只返回 schedule_id 为 3 的执行实例

#### Scenario: 详情展示调度来源

- **WHEN** 用户查看由调度触发的执行详情
- **THEN** 接口返回关联调度摘要（规则名/调度方式），前端展示来源与调度频率


### Requirement: 时间戳时区

系统 SHALL 按项目 `timezone` 配置（默认 `Asia/Shanghai`）写入并返回执行实例的 `created_at`/`updated_at`，执行列表与详情页展示该时区的本地墙钟时间；旧库中由 SQLite 写入的 UTC 审计列 SHALL 在启动时一次性迁移为本地时间。

#### Scenario: 执行列表显示北京时间

- **WHEN** 项目未显式配置 `timezone`
- **THEN** 创建于北京时间 23:23 的执行实例在执行列表中显示为 23:23，而不是 UTC 15:23

#### Scenario: 旧库迁移不重复偏移

- **WHEN** 旧库首次以新版本启动
- **THEN** UTC 审计列被转换为本地时间并写入迁移标记，后续启动不再重复转换


### Requirement: 状态轮询字段一致

`GET /api/runs/{id}/state` SHALL 返回与执行列表一致的 `status` 字段（`pending/running/success/failure`），并保留 `finished`/`failure_reason` 兼容字段。

#### Scenario: 轮询直接读取状态
- **WHEN** 客户端轮询执行状态
- **THEN** 响应包含 `status`，无需仅靠 `finished + failure_reason` 推断

### Requirement: 统一创建执行端点

系统 SHALL 提供 `POST /api/runs`（body `{tree_id, inputs?}`）作为统一执行创建入口，并与 `POST /api/trees/{id}/run` 共用归一化、文档校验、入参校验与快照创建逻辑；缺少树声明的必填入参 SHALL 在创建前返回 422。

#### Scenario: 统一入口触发
- **WHEN** 客户端 POST /api/runs 传入已发布树 ID 与完整入参
- **THEN** 返回 202 与 run_id

#### Scenario: 缺少必填入参
- **WHEN** 树声明两个入参但只提供一个
- **THEN** 返回 422 且不创建执行实例


### Requirement: 状态变量截断提示

`GET /api/runs/{id}/state` 的 `variables[]` SHALL 在值被截断时返回 `truncated: true` 与 `full_length`，供前端提示完整长度。

#### Scenario: 超长字符串变量
- **WHEN** 变量值超过状态 API 展示上限
- **THEN** `value` 截断，`truncated=true`，`full_length` 为原始长度


### Requirement: 出参完整保留

`runs.outputs` SHALL 完整保存行为树最终出参，JSON 转换不得按展示上限截断；状态 API 的变量快照仍可截断并标注 `truncated`/`full_length`。

#### Scenario: 超长最终出参
- **WHEN** 行为树输出超过 2000 字符
- **THEN** `GET /api/runs/{id}` 返回完整值，不包含截断省略


### Requirement: 执行 watchdog 与基础设施故障

系统 SHALL 在文档库会话不可用时返回 503，不得降级为空 resolver 造成伪 missing_doc。系统 SHALL 在启动时清理 pending/running 遗留实例，并对超过 max_run_seconds 仍 running 的实例置 failure。
