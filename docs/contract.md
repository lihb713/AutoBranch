# AutoBranch —— 自然语言驱动的 Web 自动化工具

> 本文件是 AutoBranch 的产品介绍与文档语法契约初稿（v2.0：能力插件化重构）。
> 它是后续一切功能实现的地基：**先定义清楚产品的使用方式，再谈页面理解与实现细节**。

---

## 1. 产品定位

AutoBranch 是一个基于自然语言的 Web 自动化工具。用户编写一份**行为树文档**（结构化书写流程，叶子内容用自然语言描述"要在网页上做什么"），AutoBranch 借助大语言模型（LLM）理解页面、执行节点、并输出操作日志与页面截图供回溯。

一句话概括：**你写流程，AutoBranch 替你跑网页。**

### 1.1 核心价值

- **文档驱动**：流程即文档，可读、可复用、可审计、可版本管理
- **自然语言**：用户不必懂 CSS / HTML / XPath，用日常语言描述"做什么"
- **可回溯**：每一步自动记录操作日志 + 页面截图，事后可核对
- **可对接任意模型**：用户配置自己的 LLM 接口（OpenAI 兼容的 base_url + api_key）

### 1.2 非目标（第一版）

- 不做视觉模型驱动（成本高、模型不普及）——采用非视觉的 DOM 观察方案
- 不做运行时的用户交互——批处理模式，遇意外即终止并出报告
- 不接入 Anthropic / Gemini 等非 OpenAI 兼容厂商（后续按需适配）
- 不做无限智能代理——**流程节点间的流转是确定的，LLM 只在单节点内行使有限的执行权**

---

## 2. 设计哲学（最高原则）

AutoBranch 的一切设计围绕一条最高原则：

> **流程节点之间的流转过程是确定的，不允许 LLM 自由发挥。**
> **每个叶子节点由 LLM 驱动，负责页面理解、动作执行与结果判断。**

这一定义拆分出三层职责，彼此正交：

```
┌────────────────────────────────────────────┐
│  ① 控制流层（确定性）                          │
│     步骤顺序 / 分支 / 循环 / 流转             │
│     完全由行为树结构决定，LLM 无权决定"下一步"  │
├────────────────────────────────────────────┤
│  ② 信息流层（确定性）                          │
│     变量定义 / 提取 / 引用 / 断言             │
│     跨文档/帧信息传递，规则引擎保证可校验        │
├────────────────────────────────────────────┤
│  ③ 单节点执行层（LLM 有界代理）                 │
│     观察理解页面 / 定位目标 / 执行动作 / 验证     │
│     LLM 只在此层内行使权力，范围限于"当前节点"     │
└────────────────────────────────────────────┘
```

### 2.1 双形式定位

任何对页面元素的描述，都支持两种形式并存：

- **自然语言**（用户友好）：如"点击登录按钮"
- **CSS / 选择器提示**（程序友好）：如 `CSS: button[type=submit]`

```
操作: 点击 "登录" 按钮
  CSS: button[type=submit]     ← 可选提示，命中优先
```

自然语言负责表达"意图"，CSS 负责提供"精度"。用户按自己的能力书写，能写多少写多少，缺的部分由 LLM 理解补足。

### 2.2 失败即止（无逃生通道）

这是与"智能代理"方案的关键区别。**执行中遇到任何意外**（弹窗遮挡、断言失败、定位失败、超时），AutoBranch **不会让 LLM 自由接管绕路**，而是：

1. 记录完整日志 + 截图
2. 终止当前流程
3. 提示用户"此步骤需要补充/修正文档"

用户据此完善行为树文档后重新运行。**换来的是：同一份文档，任何时刻运行的结果、日志、截图都是可比的** —— 这对审计、报表、批量处理场景至关重要。

---

## 3. 整体工作流

AutoBranch 分两个阶段运行：

```
┌─────── 阶段一: 书写行为树文档（用户在场）────────────┐
│  ┌────────────┐   ┌──────────────┐   ┌──────────┐  │
│  │ 用户直接书写  │──▶│ 行为树文档(结构化)│──▶│ 清晰度校验 │  │
│  │ 行为树文档   │   │   (yaml/dict) │   └────┬─────┘  │
│  └────────────┘   └──────────────┘      不通过│        │
│                                              ▼        │
│                                 返回用户修正文档 ──▶ 循环  │
│                                              │        │
│                                         通过(用户确认)  │
└──────────────────────────────────────────────┬─────────┘
                                               ▼
┌─────── 阶段二: 批处理执行（无用户）─────────────────────┐
│  程序解析行为树 → 遍历执行 → 日志 + 截图 + 报告          │
└──────────────────────────────────────────────────────┘
```

### 阶段一：书写行为树文档

- **用户直接书写行为树文档**（yaml/dict 格式，见 §4/§5.7），结构由用户确定，LLM 只填充叶子内容（操作/判断的自然语言描述）
- **清晰度校验**：程序解析行为树文档并校验（结构合法、引用存在、变量契约一致、循环有界），不通过则返回用户修正
- 反复迭代，直到行为树文档清晰、可执行，用户确认后才进入执行

### 阶段二：批处理执行（Run）

- 程序**解析行为树文档**为内部行为树对象
- 确定性编排器**遍历行为树**，组合节点纯程序流转，叶子节点（Action/Condition）激活 LLM 有界代理：理解页面 → 定位 → 执行/判断
- 全程记录节点执行情况 + 截图（§5.8.3 报告机制）
- 遇意外即终止，输出执行报告 + 回溯报告

---

## 4. 行为树文档格式（契约核心）

> **用户直接书写行为树文档**（yaml/dict），LLM 只填充叶子内容。结构由用户完全控制，这是确定性的来源。

### 4.1 文档结构总览

**一份行为树文档 = 一棵行为树（一文档一树，统一槽位模型）。** 文档顶层键：

```
tree: <名>                 # 树名（必须 = 文档名）
inputs: {名: 类型}          # 可选：文档级入参声明（名须为 ASCII 标识符）
outputs: {名: 类型}         # 可选：文档级出参声明（名须为 ASCII 标识符）
timeout / retry / browser  # 可选：全局配置覆盖（保留名，见 §4.2）
nodes:                     # 节点对象池（平铺定义全部节点）
  n1: {type: Root, name: 根, body: n2}
  n2: {type: Sequence, name: 主流程, actions: [n3, n4]}
  n3: {type: Step, name: 登录, action: n5, expect: 出现"工作台"}
  n5: {type: Action, name: 点登录, description: 点击"登录"按钮}
root: n1                   # 主树根引用（必须指向 type: Root 节点）
```

- **`tree` 名必须等于文档名**（否则 `structure.name_mismatch`）；缺失 `tree`/`nodes`/`root` 均报结构错误。
- **节点对象池 + 统一槽位**：全部节点在 `nodes` 下按 `id` 平铺定义；**节点间一切动作关联经语义命名槽位字段引用子树根节点 id**。节点类型见下表。
- **纯树结构**：一个节点不可被多个槽位引用（否则 `structure.duplicate_reference`）；主树与各游离树均须无环（`structure.cycle`）。
- **游离树**：未被任何槽位字段引用的节点即游离树根，允许存在（支持草稿保存）；编辑器在游离区展示，不与主树联通。
- **根节点**：每份文档恰有一个 `type: Root` 节点（真实节点类型，固定 1 槽 `body`），`root` 指向它；执行即执行根节点的子节点。
- **复用 = 跨文档引用**：把公共流程写成另一份文档，用 `ref: <文档名>` 引入（见 §5.7.3）；同文档内不存在可复用子树（复用一律跨文档）。

**节点类型（统一槽位模型）**：

| 节点 | 核心语义 | 槽位字段（值=子树根 id） | 自有字段 |
|---|---|---|---|
| Action | 叶子：执行一个操作 | — | `description`、`timeout`（可选，节点级超时秒数） |
| Step | 操作 + 验证（Action+Condition） | `action` | `expect`（条件） |
| Root | 树的根，执行其主体 | `body` | — |
| Sequence | 顺序执行 | `actions`（列表） | — |
| IfThenElse | 判 `if` 分流 | `then`、`else` | `if`（条件） |
| Branch | 先操作再按条件分流 | `action`、`branches[].action` | `branches`（[{when,action}\|{otherwise,action}]） |
| Retry | 反复执行直到成功 | `body` | `max` |
| LoopUntil | 每轮先判条件再执行 | `action` | `until`（条件）、`max` |
| ForEach | 遍历列表/数组逐项执行 body | `body` | `variables`（名→值表达式）、`on_failure`（continue/abort）、`break_on_success`（可选） |
| Parallel | 按列表/数组项并发执行 body | `body` | `variables`、`on_failure`（continue/abort）、`max_concurrency`、`collect: {target, fields}` |
| ref | 跨文档引用（叶子） | — | `target`、`args`、`returns` |
| FunctionCall | 叶子：确定性调用插件函数（不经 LLM） | — | `function`、`args`、`kwargs`、`returns` |
| Define | 叶子：确定性声明变量（不经 LLM） | — | `vars`（`{名: {type, value}}`）、`overwrite`（默认 true） |
| Debug | 调试叶子：记录变量值到报告 | — | `variables`（变量名列表） |

**Condition 是概念性节点**（用户不可感知独立类型），内嵌为自有字段：`Step.expect`、`IfThenElse.if`、`Branch.branches[].when`、`LoopUntil.until`。

**FunctionCall 节点**（能力插件化新增）：确定性调用插件框架注册的函数，不经 LLM（与 ref 同构的"函数版"）：

```
type: FunctionCall
function: compute.multiply # 全名：插件名.函数名（跨插件可同名）
args: [a, b]              # 实参列表（本树裸变量名或字面量，按序对应函数入参）
returns:
  total: int                # 接收名 → 类型（按序对应函数多返回值）
```

- 函数不存在 / 实参求值失败（变量未定义）/ 执行失败 → 该节点 FAILURE，失败原因含函数全名与错误。
- 实参从当前帧求值；返回值按 `returns` 回收写父帧（按声明类型 coerce）。
- `function` 指向的能力来自插件集（M7）；引擎核心不感知具体能力（能力经插件框架 M3 分发）。
- FunctionCall `args` 按函数参数声明顺序填写；`kwargs` 按参数名传命名参数；`args` 与 `kwargs` 合并后校验必填参数，必填参数也可由 `kwargs` 提供，前端属性面板会从 `kwargs` 回显；可选命名参数可省略；`args`/`kwargs` 值可为字面量、`Param.x` 或嵌套 dict/list（YAML 原生容器保留，不转 Python repr 字符串）。
- `args`/`kwargs` 的字符串值若完整匹配 `Param.x`，传入变量原值；若为嵌入文本（如 `stat /tmp/Param.filename`），则把 `Param.x` 替换为变量值的文本摘要。普通字符串字面量保留前后空白，仅 bool/数值识别使用 trim。
- **函数标识 = 全名 `插件名.函数名`**（如 `compute.add`）：同一插件内函数名唯一，**跨插件允许同名**（如 `compute.sort` 与 `mylib.sort` 共存）。
- **LLM 工具名转义**：对 LLM 暴露的工具名为转义全名（`.` → `__`，如 `compute__add`；多数 OpenAI 兼容 API 拒绝含点号工具名），叶子分发时按转义名反查回全名。
- **保存/执行前校验**：服务端保存（`/api/trees`）与执行前，经共享插件注册表校验 FunctionCall 的 `function` 存在性与 `args` 参数对齐；函数不存在 / 参数不匹配时保存被 422 拒绝。

**Define 节点**（变量声明，确定性叶子）：

```
type: Define
vars:
  baseUrl: {type: str, value: "https://example.com"}
  retries: {type: int, value: "3"}
  alias:   {type: str, value: "Param.baseUrl"}   # 从本帧拷贝/重命名
```

- `vars` 个数不固定；变量名须为裸 ASCII 标识符，`type` 为类型 token（核心 str/int/float/bool/array/object/generics/page_ref，或插件已注册自定义类型）。
- `overwrite: false` 时，若当前帧或父帧已有同名变量则保留原值、跳过赋值；默认 true。
- `value` 可为标量字面量 / `Param.x`；`object`/`array` 也可直接写 YAML dict/list（解析后以 JSON 文本保存并由运行时构造）。
- `value` 为字面量，或 `Param.<名>`（读取本帧变量做拷贝）；按 `type` coerce 后写入本帧 `this/<名>`。
- 声明变量计入"已定义"，供后续 `Param` 读取；`Define` 不经 LLM、无截图。

### 4.2 配置参数（工具定义名称语义, 用户可覆盖）

**超时 / 重试 / 浏览器 等配置参数的名称与语义由工具固定**（保留名 `timeout` / `retry` / `browser`），全局默认来自**工具配置文件**，初始化行为树时自动注入根级 schema。

**用户可在文档顶层（与 `tree` 同级）书写这三个保留键覆盖默认值**，作用于本文档及其 ref 子树；未写则按 §5.7.5 向上/全局默认：

```
tree: 登录
timeout: 30        # 覆盖本文档及 ref 子树的超时（秒）
retry: 3
browser: chromium

用户不写时:
  该文档帧未定义 → 向上查找祖先 → 全局默认
```

**为什么名称语义由工具固定**：配置参数是工具的运行语义（timeout/retry 的具体行为由引擎定义），故只有这三个保留键被识别为配置覆盖；这样既保留作者对本文档流程的配置权，又避免同一参数被不同作者理解成不同含义。引用他人文档时，应尊重该文档自己的配置（作者最了解自己的流程）。

### 4.3 复合节点（用户书写的主要单元）

用户直接书写行为树时，以**复合节点**（常用操作组合）为主。**统一槽位模型下，复合节点的"动作"部分一律经槽位挂子树根节点**（可为 Action 叶子、Step、Sequence 或任何类型），节点自身只保留核心语义：

```
Action     叶子：执行单个操作（description）
Step       操作 + 验证（其 action 槽位挂操作子树，expect 为验证条件）
Branch     操作后多条件分支（其 action 槽位挂前置操作子树，branches[].action 挂各分支子树）
LoopUntil  循环直到条件成立（其 action 槽位挂每轮循环体）
IfThenElse 直接按页面状态分支（then/else 槽位挂分支子树）
Retry      失败后重试（body 槽位挂重试体）
```

**复合节点是用户书写视图，不是引擎节点**——解析行为树文档时，复合节点被展开为基础节点组合，**引擎生成的行为树对象只含基础节点，复合节点无感知**：

```
Step       = Sequence(Action + Condition)    单步操作 + 验证（Action 为其 action 槽位子树）
Branch     = Action + Selector               操作后按顺序分流（action 槽位子树 + branches 分流）
LoopUntil  = Repeat 循环                      直到页面条件满足（action 槽位子树为循环体）
IfThenElse = Selector                        直接按页面状态分流（then/else 槽位子树）
Retry      = Repeat 循环                      直到 body 槽位子树执行成功

展开时机: 行为树文档解析层 (程序化, 确定性)
  → 引擎遍历/LLM 执行时, 看到的都是基础节点
  → 复合节点只是给用户的书写便利
```

**复合节点精确语义：**

```
Step:       单步操作 + 验证 (含义明确)
            = Sequence(Action + Condition)

Branch:     操作后按结果分流
            按顺序检查 branches 的 when 条件
            → 第一个匹配的分支生效 (顺序优先)
            → 若多个 when 都满足, 走第一个匹配的
            → 无匹配则走 otherwise (若有)
            = Action + Selector(顺序检查, 第一个命中即走该路径)

LoopUntil:  循环直到页面条件满足
            每轮开头检查 until 条件
            → 条件满足 → 退出循环 (SUCCESS)
            → 条件不满足 → 执行 action → 再检查...
            → 达到 max 仍未满足 → 整体 FAILURE (安全闸)
            = Repeat(循环体=Action, 每轮先判 until)

Retry:      与 LoopUntil 基本一致, 但判断条件是"子节点是否执行成功"
            每轮直接执行 body
            → body 成功 → 退出 (SUCCESS)
            → body 失败 → 重新执行 body (重试)
            → 达到 max 仍失败 → 整体 FAILURE
            = Repeat(循环体=body, 每轮后判成功与否)
            (Retry 的终止条件是子节点执行结果, 而非页面条件)
```

**LoopUntil vs Retry 的对比：**

```
LoopUntil: 每轮【先判】until (页面条件) → 不满足才执行 action
Retry:     每轮【直接】执行 body → 成功即退, 失败重试
```

**IfThenElse：**
```
IfThenElse: 直接按页面状态分支 (不先操作)
            = Selector, 先判 if 条件 → then 分支 → 否则 else 分支
```

#### 4.3.1 Step：单步操作 + 验证

```
Step:
  action: n5                        ← action 槽位挂操作子树（此处为 Action 叶子）
  expect: 出现"工作台"              ← 验证条件 (Condition，内嵌字段)

Action:
  description: 点击"登录"按钮        ← 自然语言描述, LLM 归约 + 定位
    CSS: button[type=submit]
```

#### 4.3.2 Branch：操作后多条件分支

```
Branch:
  action: n2                        ← action 槽位挂前置操作子树
  branches:                         ← 各分支 action 槽位挂分支子树根 id
    - when: 出现"工作台"
      action: n3
    - when: 出现"密码错误"
      action: n4
    - otherwise:
      action: n5
```
> 分支子树可为任意类型（Action / Step / ref / ...）；跨文档复用由 ref 子树承担（§5.7.3），不再有"分支目标 = 裸文档名"写法。

#### 4.3.3 LoopUntil：循环直到

```
LoopUntil:
  action: n6                        ← action 槽位挂循环体子树
  until: 无"批准"按钮存在            ← 终止条件 (Condition，内嵌字段)
  max: 50                           ← 循环上界 (安全闸)
```

#### 4.3.4 IfThenElse：按页面状态分支

```
IfThenElse:
  if: 存在"下载成功"提示             ← 判断条件 (Condition，内嵌字段)
  then: n7                          ← then 槽位挂成立分支子树根 id
  else: n8                          ← else 槽位挂否则分支子树根 id
```

#### 4.3.4b ForEach：动态遍历

```yaml
n_foreach:
  type: ForEach
  name: 遍历环境
  variables:
    env_id: Param.env_ids       # 列表：JSON 数组字符串或数组值
    label: "固定值"              # 非列表：每轮同值
  body: n_body
  on_failure: continue          # continue | abort
  break_on_success: true        # 可选：body 成功后提前终止
```

- 列表变量长度必须一致；无列表变量则循环 1 次；空列表循环 0 次。
- `break_on_success`（默认 false）在 body 成功后提前结束循环；失败仍按 `on_failure` 处理。
- `on_failure=continue` 容忍部分迭代失败；若**全部迭代失败**，整体返回 FAILURE 并保留首个失败原因。
- 每轮在**临时子帧**写入 item 变量，body 通过 `Param.变量名` 读取（可向上读取当前行为树帧）。
- 子帧复用（保证 `transform.append` 等跨轮累积结果），循环结束移除；item 变量对外不可见。
- `continue`：单轮失败跳过继续；`abort`：立即失败。
- Ref 子树的 args 可引用当前 ForEach item；Ref 帧挂 root（变量隔离）。

#### 4.3.4c Parallel：并发遍历

```yaml
n_parallel:
  type: Parallel
  name: 并发检查
  variables:
    host: Param.hosts
  max_concurrency: 4
  on_failure: continue
  collect:
    target: results
    fields: [status, detail]
  body: n_body
```

- `variables` / `body` 与 ForEach 同构；列表变量长度必须一致，无列表变量时执行 1 次，空列表执行 0 次。
- 每个迭代创建独立线程帧；线程可读父帧/祖先帧，但不得写父帧/祖先帧。
- item 变量写入线程帧；线程内新建变量也仅在线程帧中有效。
- `max_concurrency` 为正整数（默认 4）。
- `on_failure=continue`：部分失败仍 SUCCESS，全部失败 FAILURE；`abort`：任一失败 FAILURE。
- `collect.target` 指定父帧结果变量；`collect.fields` 指定从每个线程帧收集的变量名。结果是字典列表，按迭代顺序，每项包含 item 名与收集字段；字段缺失为 null。
- 收集结果在 Parallel 结束后统一写入父帧，是 Parallel 唯一的父帧变量写入。静态作用域校验中，`collect.target` 对后续节点可见；body 内局部输出只对 body 内可见。
- 所有子节点报告带 `parallel` 标签（`Parallel#N[迭代]`）；Parallel 报告 details 含成功/失败数与逐项结果。
- 并发插件需线程安全；浏览器页面操作不建议并发。

#### 4.3.5 Retry：失败重试

```
Retry:
  max: 3
  body: n9                          ← body 槽位挂重试体子树根 id

n9:
  type: Step
  action: n10
  expect: 出现"下载成功"
```

#### 4.3.6 Debug：调试输出

```yaml
n_debug:
  type: Debug
  name: 查看变量
  variables: [result, rows]
```

- 读取当前帧（可向上读父帧）变量，写入节点报告 details；
- 不写变量、不改变执行流，恒 SUCCESS；
- 变量不存在记录 `<未定义>`。

### 4.4 清晰度校验标准（行为树文档是否合格）

程序解析后机器可校验的标准（不满足则打回用户修正）：

- 行为树结构**合法**（节点类型正确、嵌套关系有效）
- 复合节点**展开后合法**（展开为基础节点后可被遍历）
- 所有文档引用**存在**（`ref:` 指向的文档可经解析器加载）
- 循环有**上界**（`max` 或 `最大循环轮数`）
- 变量契约**一致**（引用的变量在其可见作用域内，见 §5.7.4）
- 引用带输入声明的文档时 **args 数量/类型与被引 inputs 对齐**（§5.7.3 绑定契约）
- 每条动作目标**可定位**（有 CSS 或有 LLM 可映射的自然语言）
- 每步**有验证条件**（Step/Branch 等的 expect/判断，否则该步成败无法判定）
- 所有条件谓词**结构可校验**（判断由 LLM 结合语义图完成，见 §5.6）

---

## 5. 两层结构：书写层与执行层

**关键区分：用户书写（结构）≠ 引擎执行（节点）。** AutoBranch 是自然语言驱动的工具，但**结构完全由用户控制**：

```
┌── 书写层（用户可见, 结构化行为树文档）──────────────┐
│  用户直接写行为树文档 (yaml/dict):                  │
│    tree: 登录                                     │
│    inputs: {username: str, password: str}         │
│    nodes:                                         │
│      n1: {type: Root, body: n2}                   │
│      n2: {type: Sequence, actions: [n3, n4]}      │
│      n3: {type: Step, action: n5, expect: ...}    │
│      n5: {type: Action, description: 填账号}       │
│      n4: {type: Step, action: n6, expect: ...}    │
│      n6: {type: Action, description: 填密码}       │
│    root: n1                                       │
│    （结构=用户确定, 叶子内容=自然语言, LLM 填充）     │
└──────────────────────────────────────────────┘
              │ 程序解析 (无 LLM 转换结构)
              ▼
┌── 执行层 / 行为树对象（引擎执行, 确定性）───────────┐
│  内部行为树:                                      │
│    Sequence:                                     │
│      - Action(type, 定位意图)                    │
│      - Condition(出现"工作台")                    │
│    （统一节点, 引擎遍历执行, 叶子由 LLM 驱动）        │
└──────────────────────────────────────────────┘
```

**引擎动作函数 = LLM 执行叶子节点时的调用接口**，是内部规范，方便将自然语言动作映射为具体执行函数。**它不是用户的书写约束——用户写自然语言,LLM 归约。**

### 5.1 引擎动作函数（LLM 的执行接口）

用户写**自然语言**描述操作，LLM 在叶子节点执行时将其归约为**引擎动作函数**调用：

```
用户写: "点一下那个绿色按钮" / "click 登录" / "填写用户名"
         └──────────────────────▶ 归约为 click() / type() / ...
```

引擎动作函数是**引擎暴露给 LLM 的执行接口**，不是用户的书写约束。以下为引擎动作函数清单（LLM 在叶子执行时选择，用户无需记忆）：

```
打开页面            → open()      （返回页面引用写入变量, §5.10）
点击                  → click()
输入 / 填写 / 键入    → type()
选择 / 选下拉         → select()
勾选 / 取消勾选       → check() / uncheck()
滚动                  → scroll()
等待                  → wait()
提取信息为变量         → extract()   （见 §5.3）
```

> **注意**：流程完成/报告（finish）不由 LLM 调用，由行为树执行流程固化（§5.8.3）——它不在引擎函数清单中。

每个动作可带可选 `CSS` 提示。

> **注意**：引擎动作函数属于执行层（§5.7.2 的 Action 节点），用户书写行为树时只写自然语言动作描述，不写函数名。

### 5.2 流程层：结构化（流转 / 变量 / 断言）

**"流程怎么走"必须精确，模糊不得** —— 这是确定性的来源。**流转由用户书写的树结构（复合节点 + 文档引用）完全确定**，变量按 schema 命名空间显式管理（§5.3/§5.7.4），断言由用户显式书写（§5.5）。LLM 不决定任何流转，只在叶子节点填充理解。

### 5.3 变量：schema 命名空间机制

变量通过**带层次结构的 schema（命名空间）**管理。每次文档引用产生一个独立的执行帧（schema，类似函数调用栈帧），参数写在各自的命名空间里，**同名不冲突**。

**变量引用统一为前后有界的引用符号（与自然语言明确区分）**：

```
变量引用统一为裸变量名（作用于当前文档执行帧）:
  读取:  Param.amount                （叶子描述 / ref·FunctionCall args；执行前替换为真实值）
  写入声明: NewParam.amount[:类型]    （仅 Action 的 description；声明本动作可写变量，值由 LLM 决定）
  接收:  returns: {amount: 类型}     （ref / FunctionCall；键=裸 ASCII 名，隐式创建变量）
  声明变量: Define 节点 vars          （{名: {type, value}}，value=字面量或 Param.x 拷贝重命名）
```

> 参数**无层级概念**（一文档一树）：读/写均针对当前文档执行帧，裸变量名即可。
>
> **变量命名规则（全部变量，强制）**：
> - **读取**：`Param.<名>` 可出现在 Action / Condition 的描述文本中，以及 `ref` / `FunctionCall`
> - **点路径**：`Param.<名>.<字段>[.<字段>|.<索引>]` 可读取 dict/list 嵌套值；作用域校验针对根变量，路径缺失运行时失败。
>   的 `args` 元素（args 也可为字面量）。
> - **写入声明**：`NewParam.<名>[:类型]` **仅**出现在 Action 的 `description` 中，声明该叶子的可写
>   变量集（产出型工具 target 须在其中）。
> - **接收**：`ref` / `FunctionCall` 的 `returns` 键为**裸 ASCII 名**（隐式创建变量）；含 `.`
>   （如 `NewParam.x`）或非 ASCII → 校验错误 `syntax.invalid_return_name`（不兼容旧写法）。
> - **声明变量**：`Define` 节点的 `vars` 为 `{名: {type, value}}`，随后在本帧创建变量；
>   `value` 为字面量或 `Param.<名>`（从本帧拷贝/重命名）。
> - `inputs` / `outputs` 声明的名字即裸变量名（引用处以 `Param.<名>` 出现）。
> - **名称字符集**：`<名>` 一律为 **ASCII 标识符 `[A-Za-z_][A-Za-z0-9_]*`**，不支持中文/非 ASCII
>   （`Param.苹果` / `NewParam.金额` / returns 键 → 校验错误 `syntax.invalid_name` /
>   `syntax.invalid_return_name`）。
> - 反引号包裹（`` `Param` ``/`` `NewParam` ``）为纯文本，不替换。
> - 旧语法 `[[get:...]]`/`[[set:...]]`/`this/名` 已彻底废弃，解析到 → `syntax.deprecated`。

**机制**：
- **读取（Param.）确定性**：`Param.xxx` 出现在叶子描述中，引擎在叶子执行前从
  blackboard 读取：
  - 基本类型（str/int/float/bool/array/object）：替换为真实值文本；array/object 需递归检查，**所有元素均为基本值**才替换；
  - 不确定/引用类型（generics/page_ref），以及**包含自定义值的 list/dict**：**保留 `Param.xxx` 原文**，并在用户消息的「当前变量表」中展示变量名/类型/对象 repr，供 LLM 在函数参数中用 `Param.xxx` 引用。
  读取失败（变量未定义）→ 该叶子直接 FAILURE（程序错误）。
- **对象参数解析**：LLM 调用插件函数时，字符串参数值若完整匹配 `Param.xxx` 或 `Param.xxx.yyy`，引擎从当前帧按路径读取实际对象后传给插件
  （如 `ssh.ssh_exec(session="Param.ssh_conn", ...)`、`browser.activate(page="Param.tab")`）。
- **变量表**：每个叶子执行前把当前帧变量快照注入用户消息（`当前变量表: - 名 (类型): 值`；对象显示 repr、截断）。
- **读取变量静态校验**：`Param.x` 读取的变量必须是**本文档 inputs 声明**（调用方
  经 ref args 传入）、**本文档内 `NewParam.x` 写入声明**、**ref/FunctionCall 的 returns
  目标变量**或 **`Define` 节点声明的变量**；未定义即读取 → 清晰度校验报
  `scope.get_undeclared`（解析期拦截）。output 声明不构成读取源（输出是本文档返回给调用方的值）。
  引擎运行时写入的变量（open/get_url 的 save_to）也须配 `NewParam.x` 标注才能被读取。
- **写入（NewParam.）声明**：`NewParam.类型:xxx`（类型可省略）声明本动作的可写变量集。
  LLM 决定何时调用产出型函数，但 **save_to 目标必须在声明集内**（未声明路径拒绝）。
- **save_to 形式**：单返回值函数填字符串（取 `values[0]`）；多返回值函数填
  `{"返回参数名": "变量名", ...}` 映射（按函数 `returns` 顺序取对应值；可只保存部分返回值）。
- **声明（Define）**：`Define` 为确定性叶子（不经 LLM、无截图）。其 `vars` 逐项求值
  （字面量或 `Param.x` 读本帧）→ 按 `type` coerce → 写入本帧 `this/<名>`；求值/coerce
  失败 → 节点 FAILURE。声明的变量计入"已定义"，供后续 `Param` 读取。

#### 5.3.1 schema 的层级结构

```
root
├── 主流程(T)  schema: T/
│     └── ForEach#1  schema: T/ForEach#1/   ← 临时子帧，可读 T 帧
│           └── body 在当前 ForEach 子帧执行
├── ref 登录(A)  schema: 登录/             ← ref 帧挂 root（变量隔离）
└── ref 导出(B)  schema: 导出/             ← 与调用方平级，不嵌套

T 可读/写:  xxx（仅自身帧，单段寻址）
T 不可读写: 登录/xxx、导出/xxx             ← 跨帧经 ref args/returns 传参
ForEach 子帧可向上读取 T 帧；Ref 帧不读取调用方树帧
```

#### 5.3.2 可见性规则

```
文档/Ref 帧:
  写入 → 自己的帧（裸变量名 单段）
  读取 → 自己的帧；未定义继续向 parent（Ref 的 parent=root，不读调用方）
ForEach 子帧:
  写入 → 子帧（body 产生的非 item 变量在成功轮后回写父帧）
  读取 → 子帧；未定义继续向父帧向上查找
```

**推论：传参是"逐层"的。** T 要给"输入框"文档传参，必须先传给登录文档，由登录文档内部转发：

```
ref 登录: args: [username]       ← T 给直接子文档传参
登录内:   ref 输入框: args: [值]   ← 登录文档负责给它自己的直接子文档传参
```

**取返回值 = ref returns 回收（对称）：**
```
导出文档 B 完成后，把结果写到自己的帧 result
T 经 returns 回收: ref 导出: returns: {result: str}   ← 本树新建接收变量（按序对应 B 的 outputs）
```

#### 5.3.3 文档接口（输入输出声明）

每份文档声明自己的接口（写在文档顶层），调用方按契约传入/接收：

```
tree: 登录
inputs: {username: str, password: str}   ← 本文档需要什么（调用方经 ref args 按序注入）
outputs: {login_success: bool}            ← 本文档产出什么（调用方经 ref returns 按序接收）
nodes: ...
root: n1
```

**契约校验**：调用方引用文档时，被引文档声明的 `inputs` 必须由 ref 的 `args` 按数量/顺序/类型对应；`outputs` 由 ref 的 `returns` 按序接收（键为本树新建接收名）。不一致 → 清晰度校验报错（`ref.args_mismatch` / `ref.returns_mismatch` / `ref.name_conflict`）。

#### 5.3.4 配置参数：向上查找（与业务变量的区别）

```
业务变量 (用户定义, 命名不固定):
  文档/Ref 帧 —— 读自己的帧；未定义向 parent 查找（Ref parent=root，不读调用方树帧）
  ForEach 子帧 —— 可向上读取当前行为树帧；item 变量循环结束销毁
  跨行为树传参一律经 ref args/returns
  理由: 保持 Ref 树隔离，同时支持 ForEach 逐项读取外层变量

配置参数 (工具定义, 名称语义固定: timeout/retry/browser):
  用户可在文档顶层写保留键覆盖（作用于本文档及 ref 子树）
  向上查找 —— 自己的帧没定义, 找最近一层祖先
  理由: 配置参数名称语义是确定的, 可复用上层
  全局默认: 工具配置文件里定义, 每次初始化时注入根级 schema
```

#### 5.3.5 类型契约

每次创建变量时声明预期类型（`str` / `int` / `float` / `bool` / `array` / `object` / `generics` / `page_ref`），规则引擎据此强校验。**类型即真实存储类型**：`set` 标注驱动的 `coerce` 把网页提取值转成声明的 Python 类型后存储，转换失败则断言失败并终止。

**支持的类型集合**（M3 已落地，token 与 Python 类型映射）：

```
TYPE_REGISTRY = { str, int, float, bool, array, object, generics, page_ref }
- str      任意字符串（文本 / URL / 订单号……一切字符串）
- int      真整数（校验排除布尔）
- float    数字 / 金额（int 值可兼容写入，bool 不兼容）
- bool     布尔
- array    基本类型：Python list；文本入参必须是 JSON 数组
- object   基本类型：Python dict；文本入参必须是 JSON 对象
- generics 不确定类型：任意值（页面对象/会话/句柄等），不校验、不转换
- page_ref 核心自定义类型：PageRef（不能从文本转换）。
- 插件自定义类型：插件 `custom_types` 注册 `{token: Python 类}`，动态进入 `TYPE_REGISTRY`（如 `page_object`、`ssh_session`），不可文本构造；`GET /api/types` 暴露 owner/custom/description。
```

语义类型（金额 / 订单号 / URL / 日期 等）**不占类型位**——本质为 str/float 等基础类型；确有格式校验需求时注册为自定义类型（token + Python 类 + cast）。

```
示例:
  n3: {type: Step, action: n4, expect: Param.amount 是数字 且 在 0~100000 之间}
  n4: {type: Action, description: 提取"订单金额" NewParam.amount:float}

页面引用类型 (见 §5.10):
  open("https://.../login", save_to="登录页")   ← 类型: page_object（浏览器插件自定义类型）
  操作函数的页面绑定 = 当前页面变量指向的页
```

### 5.4 控制流（流转）

控制流完全确定性，**由用户书写的树结构表达**（§4.3 复合节点 + §5.7.3 文档引用），不依赖 LLM 识别：

```
顺序    → Sequence / Step 串联
分支    → Branch / IfThenElse（按条件分流）
循环    → LoopUntil（带上限）
重试    → Retry（限次）
引用    → ref: 文档引用（复用/跨文档）
```

**用户不写任何跳转/goto**——流转完全由树的结构化嵌套决定，这是行为树相比 goto 的核心优势。

### 5.5 断言（结果验证）

原则：断言由**用户显式书写**（"期望页面上出现什么 / 状态如何"），作为行为树的 Condition 节点求值。**不违背确定性**：判断的输入是规则生成的语义图，判断结果影响流转的方式由行为树结构确定。

**Condition 节点的求值方式（与 Action 一致，agent 式）**：

```
Condition 执行 (与 Action 相同的实现方式, 见 §5.7.2):
  输入: 节点自然语言描述 (断言) + 当前语义图
  LLM: 自主判断条件是否满足 (无需引擎介入推理)
  返回: 确定的布尔值 (结构化结果) 作为 Condition 的结果
  引擎兜底: 最大推理轮数等终止条件 (与 Action 一致的 §5.7.2.1)
```

- Condition 与 Action 的实现方式**基本一致**，唯一区别是**返回结果是确定的布尔值**（作为 Condition 节点的 SUCCESS/FAILURE 依据）
- 推理期间引擎不介入，引擎只做兜底（最大推理轮数等，同 Action）

**注意：用户没有"元素"概念。** 用户不会说"元素可见"，但会说"页面上出现'订单号：12345'""登录按钮是灰的""跳转到了个人中心"。LLM 结合语义图理解这些自然语言断言并判断真伪。

### 5.6 条件与谓词求值

断言 / 分支条件 / 循环条件支持两种显式模式：

- `mode: natural`：`text` 为单行自然语言，由 LLM 判断；不允许嵌套；
- `mode: predicate`：`expression` 为谓词表达式，由引擎确定性求值；只允许谓词函数与 `all` / `any` / `not`，不允许混入自然语言叶子。

谓词表达式规则：

- 谓词函数必须用户可见、恰好一个返回值且类型为 `bool`；
- `all` / `any` 从左到右短路，`not` 恰好一个子条件；
- 空 `all` / `any` 非法；
- 函数错误、参数错误、非 bool 返回值均让条件失败，**不等于 false**；
- 条件必须描述真实页面状态变化，避免循环无法退出。

旧裸字符串条件按 `mode: natural` 兼容；新格式必须写 `mode`。

> 注意：Condition 节点的判断需要 LLM 理解页面（见 §5.7.2），但这不违背确定性——LLM 判断的输入是语义图（规则生成），判断结果影响流转的方式由行为树结构（组合节点）确定。

### 5.7 行为树：流程的确定性编排结构

**行为树由用户直接书写**（§4），程序解析后由确定性编排器遍历执行。行为树是控制流的唯一表达，LLM 完全退出控制流层——只填充叶子内容。

#### 5.7.1 为什么用行为树

- **确定性**：树结构强制结构化，消除 goto 的悬空跳转/死循环问题
- **归一化**：执行节点和控制节点本质上都是节点，统一由引擎遍历
- **用户可控**：结构由用户书写，失败时用户修正文档，不依赖 LLM 猜结构
- **可扩展**：公共流程写成独立文档，用 `ref` 跨文档引用复用

#### 5.7.2 基础节点集（最小化）

**LLM 介入范围**：叶子节点（Action/Condition）需要 LLM 介入——**操作和判断都需要 LLM 理解页面**；组合节点（Sequence/Selector/Repeat）是纯程序确定性遍历，零 LLM。

```
Action      执行操作                                    叶子 · LLM介入
Condition   判断页面状态                                 叶子 · LLM介入
Sequence    顺序执行，任一失败即整体失败                组合 · 纯程序
Selector    分支选择（按条件选路径）                    组合 · 纯程序
Repeat      循环（带上限）                             组合 · 纯程序
Finish      完成/终止（报告）                          叶子（终点）· 纯程序
```

**内部节点模型字段**（解析器产物，供 M6 执行与 M8 报告）：
- `Node` 基类：`loc`（文档位置）；运行期帧由 ref 动态调用维护，节点不携带静态帧标识
- `ActionNode`：`description`（自然语言动作）、`css_hint`（可选 CSS 提示）、`timeout`（可选节点级超时）
- `ConditionNode`：`mode`（`natural` / `predicate`）；自然语言模式使用单行 `description`，谓词模式使用 `expression`（谓词函数与 `all/any/not` 嵌套）
- `BranchSpec`：`condition`（为 None 表示 otherwise 兜底分支）+ `child`

**叶子节点执行（agent 式）**：Action 和 Condition 与 LLM 的交互采用 agent 式——**把节点的自然语言描述 + 当前页面语义图提供给 LLM，由 LLM 自行判断调用哪些引擎函数**（与常见 agent 交互一致）：

```
Action 执行:
  输入: 节点自然语言描述 (动作) + 当前语义图
  LLM: 自主决定调用引擎函数 (click/type/select/...)
  返回: 调用的动作函数是否执行成功

Condition 执行:
  输入: 节点自然语言描述 (条件) + 当前语义图
  LLM: 自主判断条件是否满足 (与 Action 相同的 agent 式实现)
  返回: 确定的布尔值 (结构化结果) → 作为 Condition 节点 SUCCESS/FAILURE 依据
```

- **操作和判断都依赖 LLM**，故将决策权赋予 LLM（agent 式，非函数调用式）
- 引擎函数在 Playwright 基础上封装，集中管理底层公共操作能力，方便修改/扩充（见 §5.1/§10）
- **每次 LLM 需要"看"页面时，调用语义图接口生成语义图**（§8），与行为树流程结构无关

**M6 落地细节（叶子 agent 已实现）：**

```
入口: execute_leaf(node, ctx) -> LeafResult
  LeafContext: session(M0) / engine(M5) / semantic_graph / max_rounds / timeout ...

初始语义图预取:
  循环前预取一次 semantic_graph(full, 2) 注入用户消息
  (预取失败不终止, LLM 自行决策; 预取不计入 trace.calls)

结果标记约定 (提示词要求 LLM 以标记行输出, 兼容 JSON):
  Action:     结果: 成功 / 结果: 失败
  Condition:  结果: 真 / 结果: 假 (确定布尔)
              结果: 失败 (无法确定 → LLM 侧失败)

错误来源默认分类:
  程序侧仅 FatalBrowserError + LLMConnectionError / LLMTimeoutError
  其余失败 (含全部终止) 一律 "llm"
  例外: Condition 确定布尔判断 (真/假) 为正常节点结果, error_source=None

轮数语义: max_rounds (默认 20) = 工具调用轮数上限, 第 max_rounds+1 轮请求即终止

LeafTrace: 复用 M8 契约 (llm_input/llm_reasoning/decision/calls/terminator)

经验回灌 (Change C 已实现):
  采集: 整树成功 run 结束时, 逐叶子 (Action/Condition) 从 LeafTrace 蒸馏经验入库
    (experiences 表, 携带 tree_content_hash + 归一化入参 + 替换 Param 后的 description)
  蒸馏: 只保留成功调用序列 (function + 关键参数 + 结果摘要, 去 ref 化) + 最终决策;
    剔除推理文本/失败尝试/截图/时间戳; 运行时标识 (ref 编号/坐标) 不进入经验
  匹配: 节点执行时按三钥匙 (tree_content_hash + 归一化入参 + 替换后 description)
    惰性查询, ORDER BY created_at DESC LIMIT 1 取最近一条; 入参对不上/树结构变化自然不命中
  注入: 命中则在叶子用户消息末尾追加"参考经验"段, 明示"仅供参考, 以当前语义图为准;
    与当前页面状态不符时忽略经验"——LLM 无需诊断"路径错 vs 经验失效", 图为准、经验不符即弃
  老化: 每个匹配组只保留最近 N 条 (experience_retention, 默认 5); 开关 experience_feedback
    (默认开, 关闭时不采集不注入)
```

#### 5.7.2.1 引擎与 LLM 的边界（黑盒 + 兜底）

**引擎不干预 LLM 的处理过程**——LLM 是黑盒，引擎只负责告知任务、设置终止条件、记录日志：

```
引擎职责 (兜底, 不干预):
  ① 告知任务: 叶子节点描述 + 提供 semantic_graph 能力
  ② 设置终止条件: 多轮无果 → 终止该叶子 (见下)
  ③ 记录错误日志: 按错误源分类记录 (见 §9.4)

LLM 职责 (黑盒, 自主):
  自主决定调用哪些引擎函数 (可多次调用)
  调用函数失败 → 自己看错误结果修正行为 (引擎不接管)
  直到返回结果 / 触发终止条件
```

**错误边界：**

```
LLM 函数调用返回错误 (如 click 失败):
  → 作为"工具调用结果"返回给 LLM (agent 语义)
  → LLM 自己看错误信息修正 (换函数/重新定位/换元素/放弃)
  → 引擎只统计轮数, 不判断该不该重试

程序侧致命错误 (浏览器崩溃/网络断开):
  → 无法恢复, 直接终止整个流程
  → 属于程序侧失败 (§9.4)
```

**叶子终止条件（引擎兜底，防 LLM 卡死）：**

```
任一触发 → 终止该叶子 → 记为 LLM 侧失败 → 沿行为树传播:
  ① LLM 对话轮数上限 (如 10 轮工具调用)
  ② LLM 连续 N 轮无进展 (结果未变/重复相同调用)
  ③ 单叶子执行超时 (纳入全局 timeout)
```

**terminator 取值集合（M6 已落地）：**

```
round_limit / no_progress / timeout / budget / fatal_error /
llm_connection / llm_timeout / llm_error
```

**Selector 语义严格限定为"按条件分流"，不承载兜底语义**——同一节点只允许一种理解。

**失败处理**：不设失败复合节点。节点的失败沿树传播到根，由根统一决定终止 + 报告。

**断言验证的结构**：操作 + 验证 = **Sequence 包着 Action + Condition**：

```
Sequence:
  ├── Action: 点击"登录"      ← LLM 介入 (agent 式执行)
  └── Condition: "工作台"可见  ← LLM 介入 (agent 式判断)
```

#### 5.7.3 文档引用机制（ref）

**一文档一树下的复用 = 跨文档引用**：把公共流程写成一份独立文档，在需要处用 `ref` 引入；同文档内不存在可复用子树。

**引用语法**：

```
ref 节点:
  type: ref
  target: <文档名>              # 单段，总是跨文档
  args: [值...]                 # 列表，按序对应被引文档 inputs；元素为本树变量名（裸变量名）或字面量
  returns: {本树接收名: 类型}    # 字典，按序对应被引文档 outputs；类型自动取目标输出类型
```

```
nodes:
  n3: {type: ref, name: 去登录, target: 登录, args: [Param.账号], returns: {loginResult: bool}}
```

**参数绑定**（沿用 §5.3 schema 机制）：
- `args` 按序对应被引文档 `inputs`；每个元素为 `Param.x`（读本树变量）或字面量（str/int/float/bool/array/object）。
- `returns` 按序对应被引文档 `outputs`；键为**本树新建的接收变量**（裸 ASCII 名，隐式创建），值为类型（由目标文档 outputs 决定，用户不可编辑）；被引文档 SUCCESS 后其输出写入本树这些变量，后续节点可 `Param.<接收名>` 引用。
- **默认接收名**：未填写时自动生成 `<节点id>_<返回参数名>`（如 `n3_urlText`）；冲突只对自动名追加 `_1/_2`；名称变更不自动改写其他位置引用。

**绑定契约（严格执行）**：
- `args` 数量 ≠ 被引文档 inputs 数量 → `ref.args_mismatch`；`returns` 数量 ≠ outputs 数量 → `ref.returns_mismatch`；接收名与本树 inputs 重名 → `ref.name_conflict`。
- 引用目标文档不存在 → `ref.missing_doc`；跨文档引用环（A→B→A 直接/间接）→ `ref.cross_doc_cycle`。

**执行语义**：ref 在解析期**保留为调用节点**（`RefNode`，不内联展开），运行期由 M7 `_tick_ref` 动态调用——经 resolver 按文档名加载被引文档，从其 `Root` 执行：求值 args → coerce 到输入类型 → `enter_frame` 建子帧并注入形参 → 递归 tick → SUCCESS 时按 returns 回写父帧 → `exit_frame` 退出子帧（帧数据保留至运行结束，供黑板上报）。

#### 5.7.4 schema 参数机制（帧模型）

```
每次文档引用产生一个独立的执行帧 (schema, 命名空间, 类似函数调用栈帧):
  root
    ├── 主流程 T:  schema T/
    │     └── ForEach#1: schema T/ForEach#1/  （临时子帧）
    ├── ref 登录(A): schema 登录/             （parent=root）
    └── ref 导出(B): schema 导出/             （parent=root）

可见性:
  文档/Ref 帧读取自己的帧；未定义向 parent 找（Ref parent=root，不读调用方）
  ForEach 子帧读取自己的帧；未定义向当前行为树帧向上找
  跨行为树传参一律经 ref args/returns

调用栈:  exit_frame 由 SchemaSpace._call_stack 恢复调用方帧（不依赖 parent）
配置继承: Ref 帧 parent=root 但 config_parent=调用方帧，配置仍按调用链继承
同名不冲突: 不同文档的 username 在不同帧, 互不干扰
```

> **注（用户 DSL）**：用户层已废除"直接写/读子帧"的语法（`子文档/变量` 多段路径、`写入:` 绑定）。传参/取返回一律经 ref 的 `args`/`returns` 显式声明；ref 为**运行期动态调用**（M7 `_tick_ref`：经 resolver 按文档名加载被引文档 → 建子帧 → 注入实参 → 从其 Root 递归执行 → returns 回收 → 退出子帧），帧保留至行为树运行结束（供黑板上报），激活帧控制访问权限。

#### 5.7.5 配置参数继承

```
配置参数 (timeout/retry/browser):
  覆盖: 文档顶层写保留键（作用于本文档及 ref 子树）
  查找规则: 自己的帧 → 向上找最近祖先 → 全局默认
  全局默认: 来自工具配置文件, 初始化时注入根级
  理由: 配置参数名称语义固定, 可复用上层
  注意: 引用子文档时, 子文档自己的配置优先 (尊重流程作者设置)
```

#### 5.7.6 完整示例

```
登录.yaml:
tree: 登录
inputs: {username: str, password: str}
outputs: {login_success: bool}
nodes:
  n1: {type: Root, name: 根, body: n2}
  n2: {type: Sequence, name: 登录, actions: [n3, n4, n5, n6]}
  n3: {type: Step, name: 填账号, action: n3a, expect: 输入成功}
  n3a: {type: Action, name: 填账号, description: 填 Param.username}
  n4: {type: Step, name: 填密码, action: n4a, expect: 输入成功}
  n4a: {type: Action, name: 填密码, description: 填 Param.password}
  n5: {type: Step, name: 点登录, action: n5a, expect: 出现"工作台"}
  n5a: {type: Action, name: 点登录, description: 点"登录"}
  n6: {type: Step, name: 记录状态, action: n6a, expect: 非空}
  n6a: {type: Action, name: 记录状态, description: 提取登录状态 NewParam.login_success:bool}
root: n1

导出.yaml:
tree: 导出
inputs: {username: str, password: str}     ← 由调用方经 args 注入
outputs: {loginResult: str}
nodes:
  n1: {type: Root, name: 根, body: n2}
  n2: {type: Sequence, name: 导出, actions: [n3, n4]}
  n3: {type: ref, name: 去登录, target: 登录,
       args: [Param.username, Param.password], returns: {loginResult: bool}}   ← 引入登录文档
  n4: {type: Step, name: 导出, action: n4a, expect: 出现"下载成功"}
  n4a: {type: Action, name: 导出, description: 点"导出"（登录结果 Param.loginResult）}
root: n1

主流程.yaml:
tree: 主流程
inputs: {account: str, password: str}
nodes:
  n1: {type: Root, name: 根, body: n2}
  n2: {type: Sequence, name: 主流程, actions: [n3]}
  n3: {type: ref, name: 去导出, target: 导出,
       args: [Param.account, Param.password], returns: {exportResult: str}}
root: n1
```
> 注：ref 用 `args: [Param.x 或字面量...]` 按序传实参、`returns: {接收名: 类型}`（裸 ASCII 名）按序接收输出；叶子内变量读写用 `Param.x` / `NewParam.x[:类型]`（旧语法 `[[get]]`/`[[set]]`/`this/` 已废弃）。

**Schema 流转路径追踪（主流程引用导出，导出引用登录）：**

```
主流程 帧: T/
  导出 帧: 导出/          ← 主流程经 args 传 导出/username, 导出/password
    登录 帧: 登录/          ← 导出经 args 传 登录/username
    登录输出: 登录/login_success
    导出经 returns 收: 导出/登录结果   ← 写入导出自己的帧
```

#### 5.7.7 行为树遍历器语义（tick）

**执行是阻塞式的**——一个节点执行完才执行下一个，与真人操作一致（一步结束再下一步）。**不需要 RUNNING 状态**：

```
节点状态只有两种: SUCCESS / FAILURE
wait 节点: 内部阻塞轮询直到条件满足/超时, 返回 SUCCESS/FAILURE
组合节点按聚合规则短路 (见下)
```

**组合节点的聚合规则：**

```
Sequence  依次执行子节点, 第一个 FAILURE 即整体 FAILURE (短路)
          → 短路后后续子节点不执行
          → 全 SUCCESS 才整体 SUCCESS

Selector  按条件分流, 第一个 SUCCESS 即整体 SUCCESS (短路)
          → 子节点按顺序检查, 命中即走该路径
          → 全部 FAILURE 则整体 FAILURE
          (注意: Selector 语义是"按条件选路径", 不承载兜底)

Repeat    循环执行子节点, 带上限
          → 到达上限 → 整体 FAILURE (防死循环)
          → 条件满足 → 整体 SUCCESS
          循环条件检查时机 (对应复合节点语义, §4.3):
          → LoopUntil: 每轮【先判】until (页面条件), 不满足才执行 action 槽位子树
          → Retry:    每轮【后判】body 槽位子树执行结果, 成功即退
```

**M7 落地细节（编排器已实现，含两点语义明确化）：**

```
Selector 明确化 (不承载兜底的落地):
  命中分支后子节点失败 → 整体 FAILURE, 不回落下一分支

LoopUntil 明确化:
  循环体 (action) 失败 → 整体 FAILURE 立即传播, 不吞失败继续循环

Engine.run(tree, config, *, resolver, blocks_tree, decl_inputs/decl_outputs, config_overrides) -> RunResult:
  RunResult.status = success/failure; failure_reason; exec_report/trace_report
  入口校验失败路径下 exec_report/trace_report 为 None (不产出报告)
  resolver: 跨文档引用解析器（ref 按文档名加载被引文档）
  blocks_tree: 文档名 -> 主树（一文档一树；根文档主树）
  decl_inputs/decl_outputs/config_overrides: 文档级接口声明与配置覆盖

叶子执行器注入形态: (node, timeout); M0/M5 由调用方经 RunConfig 接线
超时: 按 resolve_config('timeout') 继承, 文档配置覆盖对本文档及 ref 子树叶子生效
ExecState: 复用 M8 (未新增模型)
真实执行需要 llm_config + engine (M5) 注入 (M7 不构造 M0/M5)
```

**失败传播**：叶子节点 FAILURE 沿树向上传播，由组合节点聚合，最终由根决定终止 + 报告。

**超时**：全局 timeout 在节点层面生效——单个叶子执行超时即终止该叶子（§5.7.2.1 终止条件③）。

### 5.8 引擎执行基础设施

#### 5.8.1 引擎函数集（LLM 可调用的接口）

引擎函数在 Playwright 基础上封装，集中管理底层能力，方便修改/扩充。**agent 式执行下（§5.7.2），LLM 自主决定调用哪些函数**。

**两级可见性**：插件函数默认用 `@engine_function` 注册（用户与 LLM 均可见）；
技术性接口用 `@llm_function` 注册（仅 LLM 可见，不进入 FunctionCall / 函数清单）。
**LLM 工具集是全量的；用户接口是易用子集。**

```
用户可见函数 (FunctionCall / 函数清单 / 编辑器选择器):
  open(url, save_to?)  打开页面, 新建页签并成为当前活动页; 仅显式 save_to 才写变量 (§5.10)
  get_url(save_to?)    取当前活动页 URL
  scroll(direction)    滚动当前页面
  wait(条件)            等待条件满足
  （独立请求）http.request(method, url, headers?, params?, body?, json?, timeout?)
                      发起 HTTP 请求并返回 status/body/headers (requests 风格, §5.8.2)

仅 LLM 可见函数 (agent 内部能力):
  activate(page)       切换已打开页签到当前活动页
  click(ref)           点击元素
  type(ref, text)      输入文本
  select(ref, opt)     选择下拉
  check(ref) / uncheck(ref)  勾选/取消
  download(ref)        触发下载并保存文件
  upload(ref, path)    上传文件到文件选择控件
  extract(ref, 目标)   提取元素值 → 写入变量 (§5.3)
  semantic_graph(范围, LOD)  获取当前活动页的语义图 (§8.8)
  clear_requests()     清理页面请求记录
  list_requests()      列出页面请求清单
  get_response(method, url模式) 读取匹配的请求响应
  get_responses()      批量读取全部请求响应
  get_request_headers() 分析最近请求头（认证参数；用户可见，可被 FunctionCall 调用）
  get_header_value(name) 从最新请求头提取单字段（大小写不敏感）
  page_request(method, url, headers?, body?, json_body?) 页面上下文 fetch（自动携带 cookie；用户可见）
  list_tabs() / switch_tab(tab_id) 标签页管理
  press(ref, key)      按键
  click_capture / type_capture / press_capture / select_capture /
  check_capture / uncheck_capture / scroll_capture / upload_capture
                       操作并捕获触发的全部 API 响应
```

> 划分依据：依赖 `ref` / 页面上下文 / 语义图的技术性操作对直接写 FunctionCall 的用户不友好，
> 但 LLM agent 需要它们，因此仅对 LLM 开放；用户侧只保留易用、确定性强的接口。

**引擎函数集是可扩展的**——随需求增减。底层封装供 LLM 调用的 web 操作方法集，后续可按需增加或减少（如新增 download/upload、自定义复合操作等）。

> **页面操作绑定**：所有页面操作函数（click/type/semantic_graph/...）作用于**浏览器当前活动页**（最近 open/activate 的页签，§5.10）。首次打开/访问网址直接 `open(url)` 新建页签，无需先有当前页面；切换已打开页签用 `activate(page="Param.页签变量")`。

**注意**：`finish` 不是引擎函数——**流程完成/报告由行为树执行流程固化**（见 §5.8.3），不由 LLM 决定调用。

**M1 落地细节（浏览器驱动层已实现）：**

```
统一返回语义: 所有操作函数返回 OpResult(ok, error, detail)
  - open/page/screenshot 等也返回 OpResult, 产物经 detail 暴露
    (open 的页面引用在 detail["page_ref"], 截图路径在 detail["path"], 失败则 ok=False)
  - 分类错误码存于 OpResult.detail["code"] (detail 作扩展位, 三字段契约不变)
  - 元素不存在/操作失败 → ok=False + error 描述 (程序侧失败, 重试有意义)
  - 浏览器崩溃/网络断开 → FatalBrowserError 异常, 终止整个流程

ref 语义:
  - ElementRef.id 在 M1 层解释为 CSS 选择器 (确定性解析, 供 LLM 操作的定位)
  - 语义图的 ref 映射 (ref ↔ DOM 元素 id) 归 M4/M5, M1 只做确定性执行
  - PageRef.id 驱动级单调递增 (跨会话不重置, 防旧引用误绑定新页)

页面监听事件泵取: Playwright sync 的事件循环只在主线程 API 调用期间运行,
  get_response/clear 前做 ~50ms wait_for_timeout 泵取 pending response 事件
  (否则页面请求的响应读不到); 这些接口仅对 LLM 开放
```

**插件模式落地细节（能力插件化）：**

```
插件框架 (M3) + 插件集 (M7):
  - 预置插件位于 autobranch/plugins/（browser/compute/ssh/file/http/vars/transform + common 共享库）
  - 浏览器插件自包含：driver/（浏览器驱动）+ semantic_graph/（语义图）+ probe/refmap
  - 引擎核心不感知具体能力；经 registry.call(name, args) 分发

调用入口: registry.call(name, arguments) — M4 叶子 / M5 编排器按函数名分发
  - 两级能力选择: 能力概览 + use_capability(name) → 加载插件、函数追加工具集
  - 变量落笔: 产出型工具（output_param）由引擎拆目标、解析参数中的 Param.x、按 NewParam.名[:类型] coerce 写变量
  - save_to: 字符串（单返回值）或 {返回参数名: 变量名}（多返回值，可部分保存）

open(url) 变量名约定:
  仅当动作描述含 NewParam.名:generics 声明时才经 save_to 显式命名变量（页面对象等为泛型 generics）;
  省略 save_to 不保存（当前活动页由浏览器插件维护）

ref 映射 / semantic_graph / extract 类型来源 / wait/download 缺省:
  均由浏览器插件实现（见 docs/specs/M7-plugin-set.md）

类型: FunctionResult（业务值 + 报告附加信息）；插件只返回值、不写变量
```

**插件与编排器接线**：

```
M5 编排器 Engine 构造时注入共享 PluginRegistry 与 plugins_dir：
  Engine(registry=registry, plugins_dir="autobranch/plugins",
         browser=..., space_factory=lambda: schema_space, llm_filler=...)
浏览器插件经 runtime.browser_factory 复用 Engine 的浏览器实例（同一实例）
```

#### 5.8.2 HTTP 接口（单一用户入口 + LLM 内部监听）

自动化测试场景中，获取 HTTP 响应往往比理解页面更直观。**用户侧只有一个 requests 风格的方法**：

```
用户 / LLM 共用 (用户可见):
  （独立请求）http.request(method, url, headers?, params?, body?, json?, timeout?)
    → 返回响应 status / headers / body（单次调用，传入请求参数，返回响应）
    认证: 由调用方在 headers 显式提供 (通过变量/参数传入 token/cookie)
    → 不从页面会话自动提取 (不维护 cookie, 每次执行如第一次, §5.9)
    → 认证信息由流程文档的变量机制管理 (§5.3)

LLM-only (页面上下文监听, 不进入用户函数清单):
  引擎自动监听页面请求 (Playwright response 事件)
  LLM 操作序列:
    clear_requests()              ← 清理记录
    click(ref)                    ← 触发请求
    get_response(method, url模式)  ← 读取匹配的请求响应
  例: 登录后读 /api/login 的响应, 判断返回的 token

选择依据: 用户确定性调用接口用 http.request（独立请求，认证手动）；
          LLM 调用已知同源 API 用 page_request（自动携带 cookie，CSRF 头可补）；
          不知道会触发什么请求时用 *_capture 或 clear_requests→操作→get_responses。
```

#### 5.8.3 报告机制（执行报告 + 回溯报告）

报告与截图是一体的。**所有节点退出前都记录执行情况；涉及浏览器页面的 Action/Condition 叶子节点在执行后额外截图**（拍操作/判断的**结果**状态；纯计算叶子不截图），作为该节点执行报告的一部分：

```
记录时机:
  所有节点 (整个行为树的所有节点) 退出前 → 记录该节点执行情况
  浏览器 Action/Condition 叶子 (执行中实际调用了浏览器插件函数) 返回后
    → 引擎截图当前页面状态 (操作/判断结果)；纯计算叶子不截图
```

**生成两份报告：**

```
报告① 执行情况报告 (每节点执行记录 + 截图):
  每个节点:
    节点类型 / 节点描述（Action/Condition 的 Param.x 后附实际值摘要）
    执行结果: SUCCESS / FAILURE + 失败原因
    执行耗时 / 时间 / 页面 URL
    Action: 调用了哪个引擎函数, 是否成功
    Condition: 判断结果 (布尔)
    FunctionCall: 函数名 / 实际入参 args / 命名参数 kwargs / 实际出参 returns
    ForEach: 变量定义与实际值 / 迭代次数 / 失败迭代数
  Parallel: 变量定义 / 迭代次数 / 最大并发 / 成功失败数 / 逐项状态 / 收集字段
    截图 (Action/Condition 节点的页面状态)

  用途: 概览整个流程的执行结果, 每步成功/失败 + 页面快照

报告② 回溯报告 (= 执行报告内容 + LLM 推理, 不含截图):
  每个节点:
    执行情况 (同上)
    + 若该节点调用 LLM，增加明显的 LLM 推理区块:
      ================================================================
      LLM 推理过程 — 节点 [N] Action｜节点描述
      ================================================================
      [输入] / [推理] / [工具调用] / [决策] / 终止条件
      ================================================================

  用途: 深挖问题回溯 —— 为什么某步失败/LLM 为什么这么做
  纯 FunctionCall 树无 LLM 推理时，回溯报告与执行报告内容一致（除标题/截图差异）。
```

**两份报告的关系：**
- 执行报告是"结果概览 + 截图"——快速了解流程做了什么、每步如何
- 回溯报告是"过程细节 + LLM 推理"——需要深挖时查看完整推理轨迹
- 截图只在执行报告中（Action/Condition 的页面状态），回溯报告不包含截图

**M8 落地细节（报告机制已实现）：**

```
Reporter 接口 (供 M7 调用):
  record_node(node_report)        记录节点执行情况
  start_node(node_info)           节点开始执行前调用 (§12.4 "当前执行节点"唯一来源)
  capture_screenshot(page_ref)    截图 (经注入的 screenshotter 回调包装 M1, 返回路径)
  exec_state()                    可查询执行状态 (供 M9b 轮询)
  finalize() -> ReportBundle      汇总两份报告
  构造: Reporter(run_id, report_dir, screenshotter=None, total_nodes=None)
  截图注入: screenshotter: (page_ref, path) -> OpResult (M8 不直接持有 BrowserDriver)

ExecState:
  progress 为派生属性 (已完成节点数 / 总节点数), 非存储字段; finished 后恒为 1.0
  ExecState 含 run_id / status / progress / current_node / completed / finished / total_nodes
  （status 与 RunOut.status 对齐：pending/running/success/failure）

LeafTrace (LLM 推理数据契约, 定义于 M8, M6 实现时对齐):
  llm_input / llm_reasoning / decision / calls / terminator

存储布局 (供 M9b 提供):
  <report_dir>/<run_id>/ 下: NNN_<desc>.png (截图) + exec_report.md + trace_report.md
```

### 5.9 浏览器会话生命周期

**每次 run 都是全新会话（从 0 开始），不持久化**——这保证流程可复现：

```
每次 run:
  全新浏览器 context (无历史 cookie/登录态)
  全流程共享这一个 context (不按文档分)
  不持久化 cookie (跨运行不复用)

理由 (可复现性优先):
  第一次执行: 登录 → 生效 ✓
  第二次执行: 全新会话 → 登录流程再次生效 ✓
  若复用登录态: 第二次执行登录流程失效 → 破坏可复现性 ✗
```

**覆盖场景**：无登录 / 流程内登录 / 多标签页 / 弹窗 / 切换账号 / 下载。每次执行都是"冷启动"，行为可预测。

**注意**：跨运行复用登录态（持久化 cookie）**不在支持范围**——它破坏流程可复现性。

### 5.10 页面变量机制（多标签页）

**页面不是特殊实体，而是一类变量（页面引用）**。所有页面通过变量承载，操作哪个页面由**浏览器当前活动页**指明（而非变量）：

```
页面 = 一类变量值 (页面引用 P1/P2/...)
  打开: open(url) → 新建页签并成为当前活动页; 仅显式 save_to 时才写入变量
  传递: 和普通参数一样 (经 ref args 传入子文档帧)
  切换: activate(page_var) 把已存页签设为当前活动页
  生命周期: 整个行为树执行结束才释放
```

**一个 schema 可有多个页面变量**（解决多页并存）：

```
主流程 T (schema T/):
  open("https://.../login", save_to="登录页")
  open("https://.../orders", save_to="订单页")    ← 一个 schema 多个页面变量

  ref: 登录文档 A:
    args: [登录页]         ← 传页面变量 (同普通参数)
  ref: 导出文档 B:
    args: [订单页]
```

**页面变量机制规则：**

```
1. 打开页签: open(url, save_to?) — 打开 url 新建页签并成为当前活动页；
   **仅当动作描述含 NewParam.pageRef:page_ref 声明时才填 save_to** 写入页面引用；
   省略 save_to 不保存任何变量（首次打开/访问即新建页签，无"获取页面变量"概念）
2. 切回已存页签: activate(page_var) — 把已存页面变量指向的页签设为当前活动页
   （只切焦点，不新建）；描述如"切回/使用已打开的 X 页"时调用
3. 取 URL 字符串: get_url(save_to) — 存当前活动页 url 为文本（NewParam.url:str）
4. 传递: 父文档经 ref args 传子文档, 和普通参数传递完全一致
   → 子文档要用某页面, 调用方在 ref 处用 args 传入对应页面变量 (无 LLM 推断)
5. 操作绑定: 引擎函数作用于"当前活动页"
   → "当前活动页"由 M1 浏览器维护: 最近 open/activate 的页签（不依赖 schema 变量）
6. 生命周期: 页面与变量同生灭, 行为树执行结束才释放
   → 可能被子文档引用 / 作为返回值传给父文档, 故无法确定何时不再使用
```

**类型化 NewParam. 语法**：`NewParam.变量:page_ref` = 存页签引用（blackboard 存 PageRef）；
`NewParam.变量:str` = 存 url 文本。**标注即类型契约**——open 产物恒为 PageRef、
get_url 产物恒为文本，LLM 据标注选函数，写入类型由引擎函数保证。

**帧内变量单段限制**（M3 强约束）：路径在目标帧之后必须恰好一段变量名（如 `amount`）；含 `/` 或多段的路径（如 `a/b`）被拒绝——传参逐层进行（§5.3.2），不存在帧内子路径。

**LLM 视角**：LLM 每次只面对**当前活动页**的语义图（一页），跨页数据走变量、不跨页记忆。多标签页并存由 `NewParam.变量:page_ref` 命名的页面变量承载；**切换由行为树描述显式表达**（"切回 X 页"→ activate、新开/访问 → open），LLM 按描述选函数，引擎保证活动页切换确定性。

---

## 6. 与 LLM 的对接

### 6.1 接口兼容

- 用户可配置自己的 **base_url + api_key + 模型名**
- 第一版支持 **OpenAI 兼容接口**（Chat Completions / Responses）
- 覆盖 DeepSeek、Kimi、vLLM、OpenRouter 等主流开源/兼容厂商，以及 **OpenCode Go 订阅端点**（`https://opencode.ai/zen/go/v1`，`Authorization: Bearer` 鉴权，模型如 `deepseek-v4-flash`）
- 请求需携带 User-Agent 头（部分网关/Cloudflare 会拦截默认 `Python-urllib` UA）
- Anthropic / Gemini 等非兼容厂商**不在第一版范围**，后续按需适配

### 6.2 使用形态

- 无用户交互的批处理模式
- 输入：行为树文档 + LLM 配置
- 输出：执行情况报告（每节点结果 + 截图）+ 回溯报告（执行详情 + LLM 推理）

### 6.3 统一配置管理（autobranch/config.py）

**工具侧配置集中管理**（非用户行为树文档）。配置来源优先级：

```
① 代码内默认值（autobranch.config.py 中定义）
② 配置文件 autobranch.config.json（项目根；可用 --config 或 AUTOBRANCH_CONFIG 指定）
③ 环境变量覆盖（AUTOBRANCH_LLM_API_KEY 用于密钥安全注入）
```

**api_key 配置**：`api_key` 可直接写入配置文件 `autobranch.config.json` 的
`llm.api_key`（本工具内部使用，简单优先）；环境变量 `AUTOBRANCH_LLM_API_KEY`
存在时优先于配置文件（便于 CI/临时注入）。两种方式二选一即可，无需同时配置。

配置文件结构（`autobranch.config.json`）：

```json
{
  "llm":     { "base_url", "api_key", "model", "timeout" },
  "browser": { "browser_type", "headless", "timeout_ms", "ignore_https_errors",
             "channel", "executable_path" },
  "run":     { "timeout", "max_rounds", "no_progress_rounds",
               "session_timeout", "initial_graph_scope",
               "initial_graph_lod", "report_dir", "page_var", "budget_limit" }
}
```

**LLM 请求方式（自动兼容，无配置项）**：叶子请求默认走**流式**（`stream: true`）；对仅接受非流式的端点，响应被拒（HTTP 400/405/422/501 且提及 `stream`）时自动回落非流式，并按端点缓存已工作形态。流式响应按 SSE 解析（含工具调用增量）。**浏览器证书豁免**：`browser.ignore_https_errors: true` 关闭所有 HTTPS 证书校验（默认 false；内网/私有 CA 环境开启）。**浏览器二进制**：默认用 Playwright 自带浏览器（需 `playwright install chromium`）；无法下载时用 `browser.channel`（系统已安装的 chrome/msedge 等，无需下载）或 `browser.executable_path`（指定浏览器可执行文件路径，优先于 channel）。

**浏览器代理路由（浏览器插件内）**：代理决策不进行为树描述，由浏览器插件配置文件（`autobranch/plugins/browser/proxy.config.json`，格式见 `proxy.config.example.json`）按站点规则匹配——`default` 兜底 + `profiles`（system / direct / 自定义 server+凭据）+ `rules`（站点模式 → 代理，首条命中）。`open(url)` 按 URL 匹配规则选择代理：命中走对应会话（context），无命中走 default；文件缺失则不启用（跟随系统代理）。注意：① 代理在**页面打开时定死**（context 级，非 per-request）；② Playwright 强制绕过回环地址（`127.0.0.1` 不走代理）；③ `direct` 模式经独立 `--no-proxy-server` 浏览器承载。

加载接口：`AutoBranchConfig.load(path=None)` → `to_llm_config()` /
`to_browser_config()` / `to_run_config(**overrides)`，供 CLI/服务/M9b 统一接线。

**报告目录**：`run.report_dir`（默认 `reports`，相对项目根解析），每次 run
写入 `<report_dir>/<run_id>/`（截图 + `exec_report.md` + `trace_report.md`）。

**端口约定**：本机 **8000 与 5173 端口被 NexusOps 项目占用，禁止使用**。
AutoBranch 使用独立端口组：M9b 后端本地开发用 **8001**（`uvicorn autobranch.server.main:app --port 8001`），
前端 Vite dev 固定 **5174**（`autobranch/frontend/vite.config.ts` 已设 `strictPort: true`），
`vite.config.ts` 的 `/api` 代理 target 指向 `http://127.0.0.1:8001`。
一键启动：项目根 `dev-restart.ps1`（`powershell -ExecutionPolicy Bypass -File .\dev-restart.ps1`）。

---

## 7. 语义图（Semantic Graph）—— 页面理解的输出契约

> 页面理解的核心目标：**把原始 DOM 加工成 LLM 容易理解、包含页面有效信息、体现元素关联关系的格式。** 这个输出称为**语义图**。

### 7.1 设计动机

直接让 LLM 阅读原始 DOM 是不够可靠的（不可靠、token 昂贵、元素关联关系散落在结构里）。语义图是对原始页面信息的一次**意义投影**：它不是 DOM 的复制品，而是只保留"对定位/提取/断言三个任务有用的信息"并显式表达元素间关联的结构化视图。

### 7.2 两个消费者、一个内容模型

语义图有**两个消费者**，但底层是**同一份内容模型**：

```
┌─ 引擎（内部对象模型）──────────────────────┐
│ 结构化的图: 节点 + 带类型的边, 可机器校验   │
│ ref 映射 / 断言求值 / 关联计算 都在这层      │
└──────────────────────────────────────────┘
   ▼ (序列化)
┌─ LLM（看到的文本形式）────────────────────┐
│ 只为可读性服务, 不要求可被机器解析          │
└──────────────────────────────────────────┘
```

**关键原则：**
- 引擎持有完整结构化图（对象模型）；LLM 只看到一份为阅读优化的序列化文本
- **不要试图让文本格式同时兼顾"机器可解析"和"LLM 好读"**——会两头不讨好
- 序列化只为 LLM 的可读性优化，不必承担被引擎解析的职责

### 7.3 节点：统一为元素节点

语义图以**元素为基准**——进图单位是元素，**文本内容作为元素的属性记录**，不存在独立的数据节点：

```
元素节点 (Element):
  代表: DOM 元素 (可交互 / 结构 / 纯文本承载)
  例:  input, button, table, row, span, p, td
  属性: role, 作用(purpose), 状态, 文本(text), 
       ref, 坐标(视觉关联的承重属性)
  文本 = 元素的属性 (text), 不单独成节点

  "¥98.00" → td 元素的 text 属性
  "欢迎回来,张三" → span 元素的 text 属性
```

**关键点：**
- **一切内容都归属于某个元素**——文本永远是元素的属性，没有"游离数据"
- 元素按性质可分为：可交互（操作目标）、语义容器（层级骨架）、纯文本承载（携带信息）
- 步骤目标是操作时关注可交互元素；目标是获取内容时关注携带文本的元素
- **携带文本的元素进图 = 文本所归属的元素进图，文本作为属性记录在该元素上**

### 7.4 空间组织：分层结构（B 方案）

元素按**语义容器层级**组织（见 §8.4），携带文本的元素作为叶子挂载在所属层级：

```
语义容器 (form / table / row / 导航)
  └─ 元素 (含文本属性)
     例:
     ROW R1
       td: text="ORD-001"  (订单号)
       td: text="¥98.00"   (金额)

  → 看到 ROW R1 就知道它的子元素含 金额="¥98.00" (文本属性)
```

- 文本是元素的属性，随元素挂载在语义容器层级中
- **不存在"游离数据"**——一切文本都属于某个元素，元素按规则进图并挂载

### 7.5 语义图数据结构（字段定义）

语义图由**图根 + 节点 + 边**组成。以下为字段定义（引擎内部对象模型的契约，LLM 看到的是其序列化文本）。

#### 7.5.1 图（Graph）

```
{
  type: "semantic-graph",
  version: "0.1",
  page: { url, title, page_type },
  regions: [Region...],          // 区域节点
  elements: [Element...],        // 元素节点 (含文本属性)
  edges: [Edge...],              // 关联关系
  changes: [Change...]           // 可选: 相对上次快照的变化
}
```

#### 7.5.2 区域节点（Region）

页面的大块作用域，提供分组与上下文。

```
{
  kind: "region",
  id: "R1",
  ref: "[F1]",                    // LLM 可见引用
  region_type: "form" | "table" | "dialog" | "list" | "nav" | "section",
  label: "登录区",                 // 区域语义 (LLM 每次生成时填充)
  scope: "...",                    // 作用域描述（可选）
  bounds: { x, y, w, h },         // 包围盒（用于视觉关联）
  child_elements: ["E1","E2"...], // part-of 边的便捷索引
}
```

#### 7.5.3 元素节点（Element）

**所有进图的元素**（可交互 / 语义容器 / 纯文本承载）共用此结构。文本作为属性记录，不单独成节点。

```
{
  kind: "element",
  id: "E1",
  ref: "[1]",                      // LLM 引用锚点（唯一）
  role: "textbox" | "button" | "link" | "select"
      | "checkbox" | "table" | "row" | "column"
      | "text" | "paragraph" | ...,
  purpose: "用户名输入框",          // 元素作用 —— 由 LLM 每次生成时填充
                                  //   (如: 用户输入框/密码输入框/导航页签)
  state: {                          // 当前状态 (程序化实时读取)
    value: "",                      // 输入值 / 选中值
    checked: false,                 // 复选框
    disabled: false,
    visible: true,
    text: "",                       // 元素的文本内容 (含纯文本承载元素)
    selected: "",                   // 下拉当前选中
  },
  options: ["全部","待审批",...],     // 下拉选项（role=select 时）
  bounds: { x, y, w, h },          // 坐标（视觉关联的承重属性）
  pair_candidates: [...],          // 可选: related-to 候选
  confidence: "explicit" | "inferred" | "ambiguous",
}
```

**两个由 LLM 每次填充的字段**（语义图生成接口的 LLM 阶段产出，见 §8）：
1. **purpose（元素作用）**：该元素在页面中的角色——用户输入框 / 密码输入框 / 导航页签 / 提交按钮 / 金额文本...
2. **related-to 关联打分**（见 §7.5.5）：该元素与其他元素的相关性

其余字段（role/state/options/bounds）由**程序化阶段**实时读取。**文本（state.text）是元素的属性**，随元素进图。

> **关于"数据"**：页面承载的值/文本（金额、订单号等）都是**携带文本的元素的 text 属性**。提取信息 = 从元素的 text 属性中提取（LLM 结合 purpose/关联定位目标元素）。

#### 7.5.4 文本承载元素（Text-bearing Element）

携带文本的元素（span/p/td 等）与普通元素共用同一结构（§7.5.3），**文本记录在 state.text 属性中**：

```
例 (td 元素):
  {
    kind: "element",
    id: "E9",
    ref: "[9]",
    role: "cell",
    purpose: "金额",            // LLM 填充
    state: { text: "¥98.00" },  // 文本 = 元素属性
    ...
  }
```

- 文本承载元素不是独立节点类型，就是元素节点，text 是其属性
- 提取/断言针对携带文本的元素：定位目标元素 → 读其 text 属性

#### 7.5.5 边（Edge / 关联关系）

三种核心关联（§7.7）。**关联是带权重的、多对多的**——不强制一对一匹配，每条关联都携带分数与理由：

```
{
  id: "ED1",
  type: "related-to" | "part-of" | "value-of",
  from: "E2",                      // 源节点 id
  to:   "E1",                      // 目标节点 id
  origin: "visual" | "structural", // 来源：视觉几何 / DOM 结构
  confidence: "explicit" | "inferred" | "ambiguous",
  score: 0.0 ~ 1.0,                // 关联强度（相对排序用，无绝对阈值）
  reason: "...",                    // 为何相关（LLM 判定理由 / 规则依据）
  detail: "视觉邻近: 左侧",          // 推断依据（可选）
}
```

**关联的多对多特性：**
- 一个文本节点可关联多个控件（不同权重）
- 多个文本节点可关联同一控件（不同权重）
- 弱关联（低分）也保留——分数代表"相对相关程度高低"，不设绝对阈值

**分数与理由由 LLM 每次生成语义图时填充**（§8），反映当前页面元素间的真实关联。每次完整生成，无跨快照累积（§9.5）。

#### 7.5.6 变化段（Changes，可选）

相对上次快照的状态变化，帮助 LLM 理解流转与引擎断言：

```
{
  type: "appeared" | "disappeared" | "changed",
  node_id: "D1",
  summary: "表单消失, 出现弹窗 D1",
}
```

#### 7.5.7 字段定义汇总表

元素节点字段（统一节点类型，文本为属性）：

| 字段 | 元素节点 | 说明 |
|---|---|---|
| id / ref | ✓ | 唯一标识 + LLM 引用锚点 |
| role | ✓ | 元素角色 (程序化) |
| purpose | ✓ | 元素作用 (LLM 每次填充) |
| state (value/checked/text/...) | ✓ | 元素当前状态, 含文本属性 (程序化) |
| options | ✓(select) | 下拉选项 |
| bounds (坐标) | ✓ | 视觉关联承重属性 |
| confidence | ✓ | 显式/推断/歧义 |

> 文本承载元素（span/p/td）与普通元素同一结构，文本在 state.text 中。

### 7.6 LLM 视角：层次树序列化契约

引擎对象模型（§7.5）通过**序列化规则**渲染成 LLM 可读的文本。LLM 视角的语义图 = 层次树风格文本。

#### 7.6.1 序列化原则

```
1. 从属关系编码进排版 (part-of)
   树形缩进表达层级, 不靠括号标注
2. 兄弟节点按视觉顺序排列 (从左到右、从上到下)
   树的层级来自结构, 兄弟顺序来自视觉 —— 化解"视觉顺序 vs DOM顺序"张力
3. 只渲染对 LLM 有用的字段
   bounds/confidence 等引擎内部字段不进文本 (绝对像素坐标不进文本)
4. ref 是 LLM 的动作引用锚点
   引擎渲染时分配, LLM 原样引用
```

**空间方位标注（§8.3 ③ 扩展）**：元素/区域行尾输出**稳定方位词**（九宫格：
`top`/`middle`/`bottom` × `left`/`center`/`right` 组合，如 `(页面top-right)`），
由引擎用元素中心相对视口计算。**这是空间语义，不是像素坐标**：

- 方位词相对稳定——页面小幅滚动/布局变化不改变"右上角"语义（像素坐标会变）
- 供 LLM 理解位置指令（"点击右上角的登录按钮"、"第5行右侧的查看按钮"）
- 仅当元素跨视口边界时才可能改变方位；每次 `semantic_graph` 生成都基于
  当前视口重新计算（M4 无缓存，§8.8）
- 需要视口尺寸（M1 快照携带 `viewport`）时才输出；无 viewport 时不输出

#### 7.6.2 渲染规则：节点 → 行

**区域节点（Region）→ 区域头**

```
REGION <region_type> <ref>   <label>
   例:  REGION FORM F1  作用域=登录区
        REGION TABLE T1  说明="订单列表, 共 10 行"
```

**元素节点（Element）→ 元素行**

```
<缩进> <role> <ref> <purpose>  [附加状态]
   例:  FIELD  [1] textbox "用户名输入框"  value=""  (关联: "用户名" 0.9·视觉邻近)
        ACTOR  [4] button  "登录按钮"
        LINK   [5] "忘记密码链接"

role 前缀映射:
  FIELD  → 输入类 (textbox/input)
  ACTOR  → 可点击动作 (button/submit)
  LINK   → 链接
  CHECK  → 复选框/单选
  SELECT → 下拉
  ROW    → 表格行
  CELL   → 单元格(框架)
```

**状态渲染（state 子集）:**
```
value="当前值"     输入值
text="..."        按钮/链接文本 (作用已含时省略)
checked / 未选中   复选框
disabled           禁用
选项=[a,b,c]      下拉选项
```

**文本承载元素 → 字段并列行**

```
<缩进> <role> [<ref>] <purpose>="<text>"
   例:  金额="¥98.00"  订单号="ORD-001"  状态="待审批"
   (文本承载元素: td/span/p, text 属性即其内容)
```

#### 7.6.3 关联关系的呈现方式（三种边各不同）

```
part-of    → 编码为缩进层级           (无需额外标注)
value-of   → 文本承载元素并列在所属元素行内  (字段语义直接可见)
related-to → 括号标注在目标元素行尾     (语义关联, 带分数, 需显式说明)

例:
  FIELD [1] textbox "用户名"  value=""   (related-to: "用户名" 0.9·视觉邻近·高置信)
  FIELD [2] textbox "密码"    type=password
```

- related-to 标注格式：`(related-to: <来源元素> <分数>·<推断依据>)`
- 分数与理由由 LLM 每次生成语义图时填充（§7.5.5），反映当前页面元素间的真实关联

#### 7.6.4 完整示例

```
PAGE: 订单列表  URL=https://orders.example.com/list

REGION TABLE T1  说明="订单列表, 共 10 行"
  表头: 订单号 | 客户 | 金额 | 状态 | 操作
  ROW R1
    订单号="ORD-001"  客户="甲公司"  金额="¥98.00"  状态="待审批"
    ACTOR [4] button "批准"
  ROW R2
    订单号="ORD-002"  客户="乙公司"  金额="¥152.00"  状态="待审批"
    ACTOR [5] button "批准"
```

```
PAGE: 登录页  URL=https://example.com/login

REGION FORM F1  作用域=登录区
  FIELD [1] textbox "用户名输入框"  value=""      (related-to: "用户名" 0.9·视觉邻近)
  FIELD [2] textbox "密码输入框"    type=password (related-to: "密码" 0.9·视觉邻近)
  CHECK [3] "记住我"  未选中
  ACTOR [4] button "登录按钮"
  LINK  [5] "忘记密码链接"
```

#### 7.6.5 引擎字段 → LLM 文本映射表

| 引擎对象字段 | 是否进 LLM 文本 | 呈现方式 |
|---|---|---|
| id | 否 | 内部标识 |
| ref | 是 | `[N]` 引用锚点 |
| role | 是 | 行首前缀 (FIELD/ACTOR/...) |
| purpose | 是 | 行内引号 |
| state.value | 是 | `value="..."` |
| state.text | 是 | 文本承载元素显示为 `作用="文本"` |
| state.checked/disabled | 是 | `checked/禁用` |
| options | 是 | `选项=[...]` |
| bounds | 否 | 不进文本(引擎内部) |
| confidence | 条件 | 仅歧义时标注 |
| 边 | 部分 | part-of=缩进, value-of=并列, related-to=括号标注(带分数) |

### 7.7 关联关系（边）：三种核心关系

语义图中的关联关系本质上是**为了让 LLM 更好理解页面**。经收敛，保留三种核心关系：

```
1. related-to (语义关联) —— 视觉语义关联
   related-to 表示两个元素之间存在语义关联, 带权重, 多对多
   权重反映"相对相关程度高低", 不强制一对一
   例: span"用户名" 与旁边的 input 有强关联(它就是用户名的输入框)
       与远处的另一个 input 只有弱关联(低分, 保留但不影响定位)

2. part-of (从属关系) —— 结构关联
   节点属于某个区域/容器
   例: 按钮属于表格行; 表格框架 (table→row→column) 帮助 LLM 理解
   row 之间本质上有语义关系(同一种事物的不同取值), 由 DOM 框架确定
   保留框架元素的从属关系有助于 LLM 理解

3. value-of (数据归属) —— 字段语义理解
   文本承载元素归属于某个字段/列 (其文本 = 该字段的值)
   例: 表头"金额"列 → 该列单元格元素的文本 ¥98.00
   注意: related-to/part-of/value-of 都是元素间的关联 (文本是元素属性)
```

**核心判断（related-to 的修正）：**
- **视觉邻近 ≠ DOM 邻近**。真实页面中，`span"用户名"` 和对应 input 可能在 DOM 里相隔多个层级、在不同子树（grid/flex 布局很常见），但人眼看到它们相邻、是"一对"
- 因此 `related-to` 的**证据来源是视觉几何（bounding box），而非 DOM 结构**——这是它区别于 part-of（结构关联）的根本
- **不是一对一匹配**：related-to 是多对多、带权重的关联。定位时不找"唯一匹配"，而是找"相对权重最高的关联"

**打分（LLM 每次生成时填充）：**
- LLM 判断元素间的关联并打分（相对排序，无绝对阈值）+ 记录理由
- **分数与理由每次生成时填充**（§8.7），无跨快照累积

**边的两种来源：**

```
结构关联 (来自 DOM 树)        视觉/语义关联 (来自布局)
part-of   从属关系            related-to 语义关联(加权多对多)
value-of  表格框架派生的列关联  (需坐标/结构支撑)
(DOM 父子关系直接可得)
```

**遗留问题（已定案）：**
- related-to 的"语义"部分由 **LLM 每次生成时判断**（见 §8.7）
- ~~序列化阅读顺序~~：已定案 —— 树层级来自结构(part-of)，兄弟节点按视觉顺序排列（见 §7.6.1）

### 7.8 与 LLM 的引用机制（ref 桥）

文本快照与引擎对象之间的映射**不依赖 LLM 猜**，而是引擎持有确定性 ref 表：

```
文本快照:  FIELD [1] textbox "用户名"
引擎对象:  { id: 17, role:"textbox", name:"用户名" }
            ↑
        [1] ↔ {id:17} 由引擎的 ref 映射表确定
```

**信任边界：**
- **语义理解归 LLM**：LLM 判断"用户说输入用户名 → 我看到 [1] 叫用户名 → 选 [1]"
- **引用解析归引擎**：`[1] → DOM 节点 → 函数调用` 全确定性，不信任 LLM

**ref 稳定性策略（两个选项，倾向 B）：**

```
A. 稳定 ref: 尽力让同一元素跨快照保持同一 ref
   (引擎用 DOM 特征/路径跟踪元素身份)
   ✓ LLM 可跨步骤引用记忆  ✗ 页面动态变化时身份跟踪很难出错

B. 会话内 ref 即用即弃 (推荐)
   LLM 每次动作前必须先取最新快照, 用最新 ref
   引擎强制: 页面状态一变化, 旧 ref 全部失效
   ✓ 无身份跟踪负担, 确定性高  ✗ LLM 不能依赖跨步骤记忆
```

B 与确定性原则一致：LLM 不跨快照记仇，每次动作前重新取快照、取新 ref（呼应"元素定位必须运行时实时做，不编译期缓存"）。

### 7.9 序列化示例（LLM 视角）

> 完整的 LLM 视角层次树示例已见 §7.6.4。本节保留早期平铺示例供对照演进。

```
PAGE: 登录页  URL=https://example.com/login

REGION FORM F1  作用域=登录区
  FIELD  [1] textbox "用户名输入框"  value=""        (related-to: "用户名" 0.9·视觉邻近)
  FIELD  [2] textbox "密码输入框"    type=password   (related-to: "密码" 0.9·视觉邻近)
  CHECK  [3] "记住我"  未选中
  ACTOR  [4] button "登录按钮"
  LINK   [5] "忘记密码链接"
```

### 7.10 关联关系的属性

- 每条边可携带**来源**（结构 / 视觉）与**置信度**
- related-to 的分数与理由由 LLM 每次生成时填充（§8.7）
- 定位失败时（LLM 侧失败）提示用户补充 CSS 提示（§9.4/§9.7）

---

## 8. 语义图生成（Semantic Graph Generation）

> 页面理解的核心目标：把原始 DOM 加工成语义图。本章定义**如何从原始页面生成语义图**。

### 8.1 三个信息源：各回答一个问题

```
┌─ DOM 树 (HTML) ────────────────┐
│ 回答: 结构问题                  │
│ 父→子→兄弟 层级 (part-of 的来源) │
│ 框架元素: form/table/tr/td/ul   │
│ 显式属性: type/placeholder/id    │
│ 局限: 不知道视觉关系, 不知道可见性 │
└────────────────────────────────┘
┌─ Accessibility Tree ───────────┐
│ 回答: 语义问题                  │
│ 浏览器算好的 role/name/state     │
│ 显式关联: label-for / aria       │
│ 局限: 不含布局, 不含隐式视觉关联, │
│       长页噪音大                 │
└────────────────────────────────┘
┌─ 空间/布局 (geometry) ──────────┐
│ 回答: 视觉问题                  │
│ 位置/尺寸/可见性/包围盒           │
│ 视觉邻近→related-to 候选         │
│ 阅读顺序 (从左到右、从上到下)      │
│ 局限: 纯几何, 无任何语义          │
└────────────────────────────────┘
```

**关键判断：三个信息源描述的是"同一批节点"的三个侧面**（DOM 节点、a11y 树节点、几何包围盒在浏览器里都指向同一 DOM 元素）。融合不是"三个信号投票"，而是**把三个侧面合并到同一个节点上**。

### 8.2 融合原则：DOM 为骨干，其余为富集

```
每个语义图节点 =
    DOM 身份(骨干)     +  a11y 语义(富集)   +  几何空间(富集)
   (id/层级/框架/内容)   (role/name/state/     (bounds/可见性/
                        显式关联)              邻近/阅读顺序)
```

为什么 DOM 是骨干而不是 a11y：
- DOM 包含**全部内容**（文本、所有节点），a11y 是派生且丢内容的（只有 accessible name）
- DOM 有精确的层级结构，是 part-of 和框架元素的来源
- a11y 只是**语义增强器**，不能独立成图

### 8.3 两阶段生成流水线

语义图生成分为**两阶段**——程序化阶段 + LLM 填充阶段：

```
程序化阶段 (每次都跑, 纯程序):
  ① DOM 爬取 → 候选节点集
     分类: 可交互 / 框架 / 内容
     过滤: 隐藏/装饰/零尺寸
  ② 结构富集: role / 层级 / part-of (来自 DOM 树)
  ③ 几何计算: bounds / 可见性 / 阅读顺序 / 空间方位 (九宫格方位词, §7.6.1)
  ④ 程序化值: input 当前值 / checked / disabled / 文本 (实时读取)

LLM 填充阶段 (每次都做):
  ⑤ 填充每个元素的 purpose (元素作用)
  ⑥ 填充元素间的 related-to 关联打分与理由

  输出: 完整语义图 (§7.5 结构)
```

**两个阶段各司其职：**
- 程序化阶段提供**客观事实**（结构/位置/状态/值）——无需理解，程序可靠获取
- LLM 填充阶段提供**语义理解**（元素作用/关联）——需要理解，由 LLM 完成

### 8.4 候选元素筛选规则

**哪些元素进语义图**——从 LLM 阅读角度出发，语义图按**语义容器层级 + 元素归属**组织，而非照搬 DOM 深度。**进图单位是元素，文本作为元素属性（§7.3）**：

```
筛选规则:
  ① 必须进 (叶子): 可交互元素 + 携带文本的元素
     可交互: input/button/a/select/textarea/checkbox/radio...
     携带文本: 有可见文本的节点 (承载信息/purpose 依据)
     → "携带文本的元素进图" = 文本所归属的元素进图
     → 该文本作为属性 (state.text) 记录在该元素上, 不单独成节点

  ② 语义容器进图 (层级骨架/区域): 
     form / table / dialog / nav / section / fieldset / ul(列表)...
     → 作为层级骨架, 提供区域边界 (REGION)

  ③ 纯定位 div/span: 不占独立层级
     → 只用于确定元素归属 (通过 DOM 祖先关系)
     → 不烧 token

  ④ 层级深度: 语义容器嵌套层数, 由 LOD 控制 (见 §9.5)

  ⑤ 过滤: 隐藏 / 零尺寸 / aria-hidden 始终剔除
```

**为什么按语义容器层级（而非 DOM 深度）：**

```
层级呈现 (推荐) vs DOM 深度 (照搬):
  REGION FORM F1                       div
    FIELD [3] 用户名输入框               div
    FIELD [6] 密码输入框                   span input
    ACTOR [4] 登录按钮                  div
  REGION NAV N1                           span input
    LINK [5] 忘记密码                    div
                                          span a
  → 层级 = 语义容器                       → 层级 = DOM 深度
  → 紧凑, 语义清晰                       → 深且噪音多
```

**关键认知——层级承载关系：**
- 共享语义容器 = 两个元素属于同一组（关系由层级体现，不需要 LLM 额外推理）
- 例：`[3]` 和 `[6]` 同属 FORM F1 → LLM 一眼看出它们是同一表单的字段
- 语义容器提供"区域边界"——LLM 知道"表单结束、导航开始"

**区域与纯结构的区分：**
- **区域（REGION）**：有语义角色的容器（form/table/dialog/nav/section...）
- **纯结构**：div/span 等纯定位元素，不占层级，只用于确定归属

### 8.5 LLM 介入：每次生成都填充语义

> 本节省的是**语义图生成**这一层面（§8）的 LLM 介入。行为树执行层面的 LLM 介入（Action/Condition 叶子节点）见 §5.7.2，两者是不同层面。

**语义图生成的每次调用，LLM 都介入填充语义字段**：

```
程序化阶段: 纯程序, 零 LLM (结构/位置/状态/值)
LLM 填充阶段: 每次都需要 LLM (purpose + related-to 打分)
```

**为什么每次都要 LLM**：
- **purpose（元素作用）**需要理解页面（"这是用户名输入框还是密码输入框"）——规则引擎无法可靠推断
- **related-to 关联打分**依赖语义理解（两个相邻元素是否构成"标签-控件"对）——规则只能给几何候选，语义判断需 LLM
- 这是语义图的核心价值：**LLM 理解的产物**，不是规则的廉价推断

**与旧设计的区别**：之前设想"规则优先、仅歧义时 LLM 兜底"——但规则无法可靠地填充语义，故改为**每次生成都由 LLM 填充语义字段**。代价是 token 开销，但换来语义图的正确性（符合 §9.5 的原则：语义图必须正确反映页面）。

### 8.6 purpose 填充（LLM）

对每个候选元素，LLM 结合结构/位置/邻近文本/显式关联，填充其**作用**：

```
对 input#1:  邻近有"用户名"文本 → purpose: "用户名输入框"
对 input#2:  type=password     → purpose: "密码输入框"
对按钮:       文本"登录"       → purpose: "登录按钮"
对导航链接:    文本"报表中心"   → purpose: "报表中心导航页签"
```

purpose 是 LLM 对每个元素"在页面中是什么"的理解，是定位（§9）和提取（§10）的依据。

### 8.7 related-to 关联打分（LLM）

LLM 判断元素间的关联，填充带权重的关联边：

```
LLM 输出 (对元素间的关联):
  span"用户名" → input#1  分: 0.9  理由: "这是用户名输入框的标签, 视觉紧邻左侧"
  span"用户名" → input#2  分: 0.2  理由: "相距较远, 且 input#2 已被'密码'语义占用"

关联多对多特性:
  多对一:   "用户名"+"请输入用户名" 都关联 input#1 (不同权重)
  一对多:   "用户名"文本 关联 input#1(强) + input#2(弱)
  弱关联:   "用户名" → input#2 权重0.2 (低到不影响定位, 但保留信息)
```

**分数与理由由 LLM 每次生成时填充**（§7.5.5），无跨快照累积。

### 8.8 语义图接口（统一入口）

```
semantic_graph(范围, LOD):
  ① 程序化阶段: DOM 爬取 + 结构 + 几何 + 程序化值
  ② LLM 填充:   每个元素 purpose + related-to 打分
  ③ 返回:       完整语义图 (§7.5)

调用方式 (agent 式, §5.7.2):
  LLM 在叶子执行中通过 semantic_graph(范围, LOD) 获取语义图
  LOD 决定信息量 (见 §9.5)

无缓存: 每次调用完整生成, 保证语义图始终反映当前页面 (见 §9.5)
```

**参数定义：**

```
范围 (范围): 语义图覆盖的页面区域
  全页 / 指定区域 (区域 id, 如 F1 / 表格 T1)
  → 控制"广度"维度 (见 §9.5 ②)
  → 区域 id/ref 规则: form→F1/[F1], row→R1 等; 范围参数匹配 id 或 ref (去括号后)

LOD (Level of Detail): 语义图的精细程度
  四维参数组合 (深度/广度/属性/关联), 划分 LOD-0~3 (见 §9.5)
  → 控制"深度/属性/关联"维度
```

**M4 落地细节（语义图生成已实现）：**

```
接口签名: semantic_graph(page_ref, scope, lod, *, probe, filler, budget_limit=None)
  probe/filler/budget_limit 由浏览器插件（autobranch/plugins/browser）接线注入

两阶段失败语义:
  爬取失败 (M1 DOM 快照) → ProgramStageError (程序侧, 可重试)
  LLM 填充失败 (含 M0 连接异常) → LlmStageError
  FatalBrowserError 保持传播 (致命, 终止流程)

related-to 打分输入边界:
  LLM 的关联打分只接受几何候选预筛集内关联 (候选集为 LLM 输入边界)

LOD 裁剪时机:
  深度/广度裁剪在 LLM 填充【前】 (省 token)
  属性/关联裁剪在【后】作用于输出 (省 token)
  part-of/value-of 边始终保留 (结构关联不随 LOD 裁剪)

预算: 超限抛 SemanticGraphBudgetExceeded, 不静默截断

返回: 完整语义图 + RefMap (ref ↔ 元素 id 映射表, 随图返回,
      供机器侧校验/断言求值用, §7.8 策略 B)
```

### 8.9 现实复杂度与当前范围边界

**当前明确不处理的场景（第一版范围外）：**

```
iframe 场景:   当前不处理跨 iframe 的语义图与操作
   → 语义图只覆盖主文档, 不合并 iframe 内元素
   → 操作不路由到 iframe 内元素

动态刷新元素:  当前不处理懒加载/虚拟滚动/动态渲染
   → 默认页面加载后所有元素都已就绪
   → 不处理"滚动才加载更多行"等动态场景
```

**已知限制（诚实标注）：**

```
可见性陷阱:   display:none / opacity:0 / aria-hidden / 视口外
Shadow DOM:  可被 a11y 扁平化, 但层级信息可能丢
Canvas 渲染:  无 DOM, 非视觉方案彻底盲区 ← 必须接受的限制
超大页面:     token 预算 → 靠 §7.6 蒸馏 + 分级呈现
```

---

## 9. 操作指令生成与元素定位（执行模型）

> 语义图（§7/§8）与引擎动作函数（§5）的衔接：**引擎函数决定"怎么操作"（方法），LLM 决定"对哪个元素"（目标）。** 本章定义执行阶段的核心——操作指令的生成与元素定位。

### 9.1 衔接点：引擎函数执行 + LLM 自主决策

agent 式执行（§5.7.2）下，引擎函数提供"能力"，LLM 决定"怎么用"：

```
"输入用户名"
    │
    ├─ ① LLM 获取语义图: semantic_graph(范围, LOD)
    ├─ ② LLM 结合描述定位: 在语义图中找到"用户名"输入框 [1]
    └─ ③ LLM 自主选择引擎函数: type([1], "admin")
                       │
                       ▼
          引擎执行 type() ← 引擎函数只负责执行, 选择权在 LLM
```

- **引擎函数提供"能力"**：click/type/select/... 是引擎封装的执行能力（§5.8）
- **LLM 自主决策**：结合描述 + 语义图，LLM 决定用哪个函数、对哪个元素
- **定位独立于引擎函数**：无论 click/type/select，定位逻辑是共用的——"在语义图里找与描述匹配的元素"

**定位同时服务于 Action 与 Condition**：Action 定位目标元素以操作；Condition 定位目标元素以判断状态（如"工作台"元素是否存在、是否可见）。两者的定位机制相同，只是后续动作不同。

### 9.2 定位任务的输入与输出

agent 式执行下，定位由 LLM 在叶子执行中自主完成（结合节点描述 + 语义图）：

```
定位的输入:
  ① 语义图 (当前页面状态, 含元素作用字段)
  ② 节点自然语言描述 (动作/条件: "用户名" / "登录按钮")

定位的输出:
  一个 ref (指向语义图中 LLM 认定的目标元素)

LLM 定位的依据 (结合语义图判断):
  ① 元素作用匹配:  语义图元素的作用字段 ≈ 节点描述 ("用户名输入框" → [1])
  ② 角色匹配:      引擎函数期望角色 vs 元素 role (type→textbox)
  ③ 关联强度:      related-to 分数 (若多个候选)
  ④ 上下文:        区域/邻近文本 (辅助消歧)
```

定位正是 LLM 把"描述映射到语义图节点"的判断过程——依赖语义图的元素作用字段（§7.5.3）与关联打分（§7.7）。

### 9.3 定位意图（Positioning Intent）

**定位意图不结构化**——采用 agent 式执行后（§5.7.2），LLM 直接结合节点描述与语义图自行判断目标，**不强制输出结构化的检索条件**：

```
用户写: "在用户名输入框输入 admin"
LLM 执行: 看语义图 → 结合描述 → 自主定位"用户名"输入框 [1] → 调用 type([1], "admin")
```

理由：操作/判断多数是简短描述，提取结构化条件收益有限，反而增加 LLM 负担。定位的正确性由语义图的**元素作用字段**（§7.5.3）保障——每个元素由 LLM 标注了作用（如"用户名输入框"），定位即"在语义图中找作用匹配的元素"。

### 9.4 错误分类：按错误源，而非断言/异常

**失败不区分"断言失败 vs 执行异常"，而是按错误源划分**——这决定处理方式：

```
按错误源分类:
  ┌─ LLM 侧失败: LLM 无法处理导致的
  │   定位失败 / 语义理解失败 / 判断失败
  │   → 属于 LLM 的能力边界
  │   → 处理: 重试无意义, 报告用户, 提示完善文档/补 CSS
  │
  └─ 程序侧失败: 确定性程序执行错误
      浏览器崩溃 / 网络超时 / 元素不存在(程序确认)
      → 属于基础设施/环境的确定性错误
      → 处理: 重试有意义 (网络抖动/元素未渲染), 等待重试
```

**定位失败明显属于 LLM 侧**。此分类比"断言/异常"更本质——两种失败的处理方式完全不同：LLM 失败重试无意义，程序失败重试有意义。

### 9.5 语义图分级（LOD, Level of Detail）

"控制语义图信息量"不是单个开关，而是**四个独立维度**的参数化组合：

```
① 深度: 语义容器嵌套层数 (见 §8.4)
   表层(区域头+顶层元素) → 深层(嵌套的语义容器内部结构)
② 广度: 纳入候选集合的元素数量
   只含直接候选 → 含邻近上下文 → 整个区域
③ 属性: 每个节点携带字段的多少
   仅role+名称 → +value → +相关文本 → +全部
④ 关联: related-to 边的详尽程度
   无 → 只列高分边 → 全部分数+理由
```

**属性维度具体定义（M4 已落地）：**

```
minimal  = role + 名称 (purpose)
standard = minimal + value
rich     = standard + options + 全量文本
full     = 全部字段
```

**LOD 分级（四维参数的组合）：**

```
LOD-0 (最简):  深度=0, 广度=只含候选, 属性=仅role+名, 关联=无
               用途: 页面概览, 快速了解有什么
LOD-1 (标准):  深度=1, 广度=区域, 属性=含value, 关联=高分边
               用途: 正常定位
LOD-2 (详细):  深度=2, 广度=整区域, 属性=含相关文本, 关联=全部分数+理由
               用途: 复杂判断/提取字段
LOD-3 (全量):  全部展开
               用途: 疑难/兜底
```

**生成方式（每次完整生成，无缓存）：**

```
每次调用 semantic_graph(范围, LOD) 都完整生成:
  ① 程序化阶段: DOM 爬取 + bbox + 可见性 + 程序化值 (每次都跑)
  ② LLM 阶段:   填充每个元素的作用 + 关联打分 (每次都做)

无缓存, 无指纹, 无失效机制
```

**为什么不用缓存**：任何页面变化（含 input 值变化）都可能影响 LLM 后续判断，**语义图必须始终正确反映当前页面**——宁可多花 token，绝不返回可能过期的语义图。故每次调用都完整生成，确保正确性优先。

**程序化值（如 input 当前值）也在每次生成中实时读取**，保证语义图反映最新页面状态。

### 9.6 多轮定位机制

定位是**由 LLM 主导的多轮搜索**——在 agent 式执行中（§5.7.2），LLM 通过多次调用语义图接口获取不同范围/LOD 的语义图，逐步缩小或调整视角，直到锁定目标。**搜索控制权完全归 LLM**：该缩小还是放大、看哪里、看多细，都由 LLM 自主决定。

```
多轮定位 = LLM 多次调用 semantic_graph(范围, LOD):
  缩小范围 (从大区域 → 候选区域 → 目标元素)
  或加深细节 (LOD 逐级提升)
  或放大回溯 (回到更大范围重新选择)
  直到定位成功 / 判定失败
```

**每一轮 LLM 决定两件事：**
1. **下一轮看哪里**（范围：哪个区域/节点）
2. **下一轮看多细**（LOD：什么级别）

**关键认知——必须有"放大"（回溯）：**
- 只有缩小是"单向收窄"，一旦早期判断错（如选错区域）就走进死胡同，永远找不到
- 完备搜索必须允许回溯：`全页面 → 表单A → (找不到) → 退回全页面/换区域 → 表单B → 找到`
- 定位的本质是搜索，完备的搜索必须有回溯能力，故放大动作不可少

### 9.7 定位终止条件

定位是叶子执行内部的一个子过程（§5.7.2 agent 式执行中，LLM 通过多次调用 semantic_graph 定位目标）。**定位终止条件是叶子终止条件（§5.7.2.1）的一个子集**——引擎提供安全边界（防死循环），但不干预 LLM 的搜索判断：

```
定位终止条件 (二选一先触发):
  ① 轮数上限: 超过 5 轮 → 定位失败
  ② 结果未变检测: 连续 2 轮 LLM 给出相同判断但无法确认
     → 视为卡住, 定位失败
  ③ token 预算: 累计语义图 token 超限 → 定位失败

叶子终止条件 (§5.7.2.1) 包含并覆盖以上定位终止
```

**第 ② 条捕获"原地打转"**：如果 LLM 连续两轮看了同一范围、得出同样的不确定结论，说明已无法进步，再给轮次也是浪费。

**终止后的处理：**

```
定位失败 → 分流:
  关键目标元素 → 报告用户, 提示补 CSS/完善文档 (LLM 侧失败, §9.4)
  非关键元素   → 放弃定位, 动作跳过或标记
```

### 9.8 执行模型总结

```
用户直接书写行为树文档 (yaml/dict, 复合节点 + 文档引用 + schema 变量)
      │
      ▼
⓪ 初始化 (§5.9): 创建全新浏览器 context (从 0 开始, 无持久化)
      注入全局默认配置到根级 schema
      │
      ▼
① 程序解析行为树文档 → 内部行为树对象
      结构不合法 → 返回用户修正  ← 清晰度校验
      │
      ▼
② 执行: 编排器按行为树结构确定性遍历 (阻塞式, §5.7.7)
      组合节点 (Sequence/Selector/Repeat) ← 纯程序, 零 LLM
      叶子节点 (Action/Condition)         ← LLM 介入 (agent 式)
      │
      ▼
③ 叶子节点: agent 式执行 (§5.7.2)
      LLM 结合节点描述 + 语义图, 自主决定调用引擎函数
      引擎只兜底: 终止条件 (§5.7.2.1) / 错误日志
      │
      ▼
④ LLM 需要看页面时 → 调用 semantic_graph(范围, LOD) 获取语义图 (§8.8)
      每次完整生成, 始终反映当前页面变量指向的页
      │
      ▼
⑤ LLM 自主定位 (多轮 semantic_graph 缩小/放大) → 确定目标 ref
      │
      ▼
⑥ LLM 调用引擎函数: type(ref, ...) / click(ref) / ... → 引擎执行
      │
      ▼
⑦ 节点退出前记录报告 (§5.8.3):
      Action/Condition 返回前 → 引擎截图
      所有节点 → 记录执行情况 + LLM 推理 (两份报告)
      → SUCCESS 走下一步 / FAILURE 沿树传播
      → 失败按错误源分流 (LLM侧 vs 程序侧)
      │
      ▼
⑧ 行为树执行结束 → 释放 context (含所有页面变量与页面)
```

---

## 10. 待解决：页面理解（后续单独讨论）

本契约已定义的**"双形式定位 + 变量提取 + 断言"**都依赖 AutoBranch 的核心能力 —— **LLM 对页面的理解**。语义图的**内容模型**（§7）、**生成方案**（§8）、**执行模型与元素定位**（§9）、**行为树编排**（§5.7）已定义，剩余待解决项如下。

### 10.1 待办清单（涉及页面理解，需在后续方案中解决）

1. **变量提取的实现**：LLM 如何从"自然语言 + 语义图"中提取字段并写入 schema 变量（衔接 §9 定位机制与 §5.3）
2. **断言求值的实现**（核心难点）：用户没有"元素"概念，如何把"页面上出现'订单号：12345'""登录按钮是灰的"这类自然语言断言，让 LLM 结合语义图可靠判断真伪（Condition 节点 agent 式执行，见 §5.7.2）
3. **语义图生成接口的实现**：§8 两阶段（程序化 + LLM 填充）落地——候选元素筛选规则（§8.4：可交互+携带文本必进、语义容器作层级骨架、纯结构归属性）、DOM 爬取/bounds/程序化值 + LLM 填充 purpose/related-to 打分；LOD 控制（深度=语义容器嵌套层数）；token 预算
4. **引擎函数集的实现**：§5.8 落地——open()/操作类函数（Playwright 封装）、semantic_graph 接口、HTTP 函数（页面上下文/独立请求两形态）、extract
5. **叶子节点 agent 式执行的提示词设计**：如何让 LLM 结合节点描述 + 语义图可靠决策（选函数/定位/判断），见 §5.7.2
6. **行为树文档解析器**：§4 行为树文档格式的落地——yaml/dict 解析、复合节点展开为基础节点、文档引用解析、schema 变量绑定、清晰度校验、确定性遍历器
7. **复合节点的字段 schema 细化**：§4.3 复合节点（Step/Branch/LoopUntil/IfThenElse/Retry）的精确语义已定（§4.3），需细化 yaml 字段 schema（when/until/max/body 等具体写法）
8. **报告机制实现**：§5.8.3——所有节点退出前记录执行情况、Action/Condition 返回前截图、生成两份报告（执行报告含截图 / 回溯报告含 LLM 推理）
9. **行为树遍历器实现**：§5.7.7——阻塞式执行、SUCCESS/FAILURE 聚合、组合节点短路、失败传播、超时
10. **浏览器会话管理实现**：§5.9——每次 run 全新 context、无持久化、全流程共享
11. **页面变量机制实现**：§5.10——open() 打开页面引用、页面变量传参、当前页面变量绑定、生命周期（行为树结束释放）
12. **叶子终止条件实现**：§5.7.2.1——LLM 轮数上限、连续无进展检测、单叶子超时

---

## 11. 命令形态（规划）

```
autobranch check 文档.yaml    # 阶段一: 解析行为树文档, 清晰度校验, 交互式修正
autobranch run   文档.yaml    # 阶段二: 批处理执行, 输出执行报告 + 回溯报告
```

---

## 12. 模块划分与架构（分模块实施依据）

> 本章定义 AutoBranch 的模块划分、各模块功能、依赖关系与实施顺序，**作为后续分模块实现的依据**。每个模块可独立实现与测试。

### 12.1 模块总览

```
M0  LLM 客户端          无依赖
M1  行为树解析器         无依赖（含 FunctionCall 节点、array/object/generics 类型）
M2  变量空间            无依赖（基本容器类型 + 泛型 + 自定义类型）
M3  插件框架            无依赖（注册/懒装配/use_capability/分发/报告接口）
M4  叶子 agent          M0+M2+M3（两级能力选择 + 变量落笔）
M5  编排器              M1+M2+M4+M6（FunctionCall 节点/插件分发/资源释放）
M6  报告机制            M3（引擎基础 + 插件附加，插件驱动）
M7  插件集              M3（browser/compute/ssh/file/http/vars/transform + 自定义插件）
M8  管理后端            M1+M5+M6+M3+M7+DB（文档/运行/插件 API）
M9  前端 UI             M8（行为树编辑器 + 插件管理页 + 调度管理页）
M10 定时调度           M8（执行入口/完成回调）+ M9（调度管理页）
```

> 原 **M1 浏览器驱动 / M4 语义图 / M5 引擎函数层** 已并入 **M7 插件集**（浏览器插件内部实现），不再作为独立模块。

### 12.2 模块功能与依赖

#### M0 LLM 客户端
```
功能: 封装 OpenAI 兼容接口; agent 会话（多轮工具调用）; 上下文/token 管理
依赖: 无
```

#### M1 行为树解析器
```
功能: yaml/dict 解析（一文档一树）; 复合节点展开; ref 引用解析;
     FunctionCall 节点解析（function/args/kwargs/returns）+ 函数存在/参数校验（经插件注册表）;
     array/object/generics/page_ref 类型 token; 清晰度校验
依赖: 无（纯逻辑; 函数存在校验可选依赖插件注册表）
```

#### M2 变量空间
```
功能: 帧模型/严格作用域（裸变量名单段，跨帧经 ref args/returns）;
     配置参数继承（向上查找）; 变量类型 TYPE_REGISTRY (str/int/float/bool/array/object/generics/page_ref)
依赖: 无（纯逻辑）
```

#### M3 插件框架
```
功能: 插件类（FunctionDef/PluginBase/@engine_function/@llm_function）; 注册表（全名 `插件名.函数名`；
     同插件内唯一，跨插件可同名；用户可见子集 vs LLM 全量）;
     双路径加载（预置插件文件系统 + 自定义插件 DB 源码 compile+exec）;
     懒装配（init/释放）; use_capability 两级能力选择;
     统一分发与产出型工具落笔; 统一报告接口; 运行上下文 PluginRuntime
依赖: 无
```

#### M4 叶子 agent
```
功能: Action/Condition agent 式执行; 两级能力选择（能力概览 + use_capability + 工具集动态增长）;
     变量写入落笔（产出型工具 target → 当前帧变量，须在 [[set]] 声明集内）;
     引擎兜底终止条件（轮数/无进展/超时）; 无强制语义图预取（提示词强调 LLM 自行获取）
依赖: M0 + M2 + M3
```

#### M5 编排器
```
功能: 行为树遍历（阻塞式 SUCCESS/FAILURE）; 组合节点聚合/短路; ref 动态调用;
     FunctionCall 节点确定性执行（实参求值 → 插件分发/懒装配 → returns 回收）;
     运行结束统一释放重资源（finally）; 维护可查询执行状态（供 M8 轮询）
依赖: M1 + M2 + M4 + M6
```

#### M6 报告机制
```
功能: 所有节点退出前记录执行情况; 报告 = 引擎基础字段 + 插件附加（按来源分组）;
     截图由浏览器插件在 semantic_graph（看页面）时产出; 执行/回溯报告; 可查询执行状态
依赖: M3（插件驱动）
```

#### M7 插件集
```
功能: 浏览器插件（驱动/语义图/页面对象自包含，open/click/extract/semantic_graph 等）;
     计算插件（四则/取模/幂/开方/聚合/排序/比较纯函数）;
     SSH 插件（直连/SOCKS5/跳板机、非交互退出码、交互式流式通道、文件平台传输、ANSI 清洗）;
     数据变换插件（路径/索引/键提取、字符串、JSON、正则、比较）;
     文件插件（工作区读/写/对比 + 平台目录/文件管理，供 SSH/浏览器互通）;
     用户自定义插件（DB 源码，仅标准库；可声明 custom_types）
     插件自定义类型：版本化注册到 TYPE_REGISTRY（page_object / ssh_session 等）
     ——浏览器插件健壮性：submit/button/reset 输入=button（标签在 value 并渲染）;
       ref 选择器按 id→文本→input[value]→真实 DOM 索引路径（nth-of-type）生成;
       open 用 domcontentloaded（不依赖可能永不触发的 load 事件）; 插件懒装配冷启动驱动
依赖: M3
实现位置: 预置插件位于 autobranch/plugins/（工具的一部分）——browser 插件自包含
     浏览器驱动（driver/）与语义图生成（semantic_graph/）; autobranch.browser /
     autobranch.semantic_graph 为兼容转发层（物理实现在浏览器插件内）
```

#### M8 管理后端
```
功能: 行为树文档 CRUD + 清晰度校验; 草稿/正式状态（draft/published）与命令式编辑;
     执行触发/状态轮询; 报告/截图存储与提供;
     插件管理 API（CRUD/校验/关联查询/删除保留引用）+ plugin 表（builtin/custom）;
     函数清单 API `GET /api/functions`（全名 + 插件 + 结构化定义，跨插件聚合）;
     引擎内嵌（§12.3）
依赖: M1 + M5 + M6 + M3 + M7
```

#### M9 前端 UI
```
功能: 行为树编辑器（后端权威文档 + 命令 API + 草稿/正式状态; 画布/槽位/ref 展开）; 行为树管理;
     执行报告页（轮询渲染）; 调度管理页（规则 CRUD/启停/立即执行/执行记录）;
     插件管理页（列表标记预置/自定义 + CodeMirror 6 编辑器
     + 保存校验提示 + 删除关联弹窗）;
     可搜索下拉（Combobox）：函数名选择器（罗列全名 + 描述，支持过滤）、
     ref 目标文档、槽位 / 分支子节点（函数返回类型只读展示，不提供类型编辑）
依赖: M8
```

#### M10 定时调度
```
功能: 调度规则（interval / cron）/ 前置依赖 DAG / 失败立即重试 / 重启错过补跑或跳过;
     执行来源标注（manual/schedule/dependency）与按调度规则过滤执行实例;
     嵌入式守护线程，统一调用 M8 RunService.start，不绕过 FIFO 队列
依赖: M8（执行入口 + 完成回调）
```

### 12.2.1 新增：FunctionCall 节点与插件能力

行为树新增 **FunctionCall 叶子节点**（确定性调用插件函数，不经 LLM）：

```
type: function
function: compute.add          # 全名：插件名.函数名（跨插件可同名）
args: [a, b]                # 位置实参（本树裸变量名或字面量，按序对应函数入参）
kwargs: {jump: {host: jump.internal}}  # 命名可选参数（可跳过中间可选参数）
returns: {total: float}    # 接收名 → 类型（类型由函数声明决定，用户只改名称；手写类型在归一化时按函数声明覆盖）
```

- 引擎核心不感知具体能力；能力全部经插件框架（M3）调用。
- 插件只返回值（业务值 + 报告附加信息），变量写入由引擎落笔。
- `array`/`object` 承载列表/字典；不确定的插件对象（页面对象/会话等）用 `generics`；`page_ref` 为自定义页签类型。
- **接收名规则**（与 ref 一致）：`returns` 键**必须**为**裸 ASCII 名**（隐式创建变量）——含 `.`（如
  `NewParam.x`）或非 ASCII 名 → 校验错误 `syntax.invalid_return_name`；变量名仅 ASCII（§4.2/§5.3，不支持中文）。
- **默认接收名与类型**：未填写时后端生成 `<节点id>_<函数返回参数名>`；类型取 `FunctionDef.returns` 声明（用户不可编辑）。例如 id 为 `n2` 的节点调用 `http.request` 自动得到
  `n2_status: int`、`n2_body: str`、`n2_headers: object`（headers 是字典）。

### 12.3 引擎内嵌形态

**引擎作为库被"行为树管理系统"后端调用**——M9b 与引擎同一进程：

```
[行为树管理系统进程]
  ├── M9b 后端服务 (HTTP API + 前端交互)
  ├── M7 引擎 (作为 Python 库直接 import/调用)
  └── 执行任务: 后端调用 引擎.run(行为树) → 轮询执行状态

内嵌的好处:
  简单 (无进程间通信)
  共享内存 (行为树对象/报告数据无需序列化传输)
  执行状态查询方便 (同一进程直接读)
```

### 12.4 前端执行报告的实时展示（轮询）

**采用定时轮询**（非流式）——前端定时查询执行状态并更新：

```
执行流程:
  ① 前端点击"执行" → 调用 M9b 执行接口
  ② M9b 触发引擎.run (M7, 异步后台执行)
  ③ M7 执行时维护"可查询执行状态":
      当前进度 / 当前执行节点 / 已完成节点报告 / 截图路径
  ④ 前端每 1 秒轮询执行状态接口
  ⑤ 前端按节点实时渲染: 节点成功/失败 + 该节点截图
  ⑥ 执行完毕 → 展示完整执行报告

选择轮询的理由:
  实现简单 (普通 HTTP 请求, 无 WebSocket 基础设施)
  节点执行粒度下 (秒级), 1秒轮询接近实时
  失败/异常也能被轮询捕获
```

**M9b 落地细节（管理后端已实现）：**

```
报告根位置: M9b 服务端报告/截图固定落盘 data/reports/（覆盖 §6.3 默认 reports），
  runs.report_path 只存相对路径; 报告经 GET /api/reports/{path} 提供（路径白名单防穿越）

run_id 语义: POST /run 返回的 run_id 为 runs 表自增 id（非引擎内部 run_id），
  引擎报告目录按服务端 run_id 对齐

轮询终态: 执行中 state 的 completed 含全部节点报告（优先读引擎内存终态快照）;
  进程重启后回落 DB 终态（completed 为空，完整报告走 /report）
  执行中获取报告: /report、/trace 返回 200 + {"status":"running"}（非 425/409）

启动恢复: 服务启动时 running 与 pending 记录均置 failure（failure_reason="interrupted"）

doc_id/帧对齐: 执行前经 validate_document(content, tree.name) 强制树名=文档名（`tree` 键 ≠ 文档 name → 422 拒绝），
  帧 doc_id 取解析出的树名

**执行实例化（Change A 已实现）：**
- **执行实例**：每次执行建模为自包含实例，触发时刻冻结快照——`content_snapshot`（行为树 yaml 全文）、
  `tree_name_snapshot`、`tree_content_hash`（执行结构指纹）、`inputs`（原始入参）；执行与重试一律基于
  快照，不读实时树内容；树被删除后历史实例仍可回看/重试（`runs.tree_id` ON DELETE SET NULL）。
- **执行结构指纹**：只由节点图 + 节点内容 + 执行配置派生（剔除树名/节点名/入参/出参声明，`sort_keys`
  规范化、列表顺序保留）；同指纹 + 同入参 + 外部条件不变 ⇒ 执行结果理论相同。
- **文档库故障**：校验/执行使用的 DbResolver 不可用时返回 503（文档库会话不可用），禁止降级为空 resolver 伪装成 `ref.missing_doc`；同一请求优先复用请求 DB 会话。
- **执行 watchdog**：默认 `run.max_run_seconds=7200`；超过时长仍 running 的实例由 watchdog 置 failure（执行超时被回收），启动时 mark_interrupted 清理崩溃遗留实例。
- **分组**：所有行为树必须归属分组；默认分组由初始化保证且不可删除。`GET/POST /api/tree-groups`、`PUT/DELETE /api/tree-groups/{id}`；`PATCH /api/trees/{id}/group` 移动分组且不改变草稿/正式状态；`GET /api/trees?group_id=` 过滤；删除非空分组时组内行为树自动移入默认分组。
- **根级入参/出参**：`POST /run` 或 `POST /api/runs`（`{tree_id, inputs?}`）可选 `inputs`（按声明类型 coerce 注入根帧，叶子 `Param.` 读取）；
  结束读根帧 `outputs` 完整落库并在报告页/列表展示（出参是最终业务结果，不做长度截断）。声明含不可由文本构造类型（仅 `page_ref`）的树禁止直接执行
  （422，仅支持 ref 调用）；缺少所声明必填入参也 422；`object`/`array` 支持 JSON 文本。可构造性经
  `GET /api/types`（`cast is not None`）单点派生。
- **队列调度**：全局并发上限（`max_concurrent_runs`，默认 3）+ FIFO 队列；`pending` 即排队中（列表显示
  序号）；并发满的新触发进排队（不再有同树 409 去重），执行结束自动调度下一个。
- **执行列表**：`GET /api/runs` + 前端 `/runs` 页（状态/来源/快照树名/入参/耗时/指纹短显/进行中轮询）；
  「查看」跳转**执行详情页** `/runs/{id}`——统一展示执行状态、行为树（快照名）、入参/出参、指纹、
  耗时与折叠的「执行快照」（触发时刻行为树内容），外加执行报告/回溯报告；`POST /api/runs/{id}/retry`
  （复制快照+入参）、`DELETE /api/runs/{id}`（删除后列表即时刷新）。
- **M10 调度**：`schedule_rules` + 守护线程；`interval`/`cron` 到点触发，前置依赖全部成功后才执行目标，
  失败可立即重试，重启按 `last_run_at` 判断错过；调度/依赖执行在 `runs.source` 标注，
  `GET /api/runs?schedule_id=` 过滤；前端 `/schedules` 管理规则。检查间隔
  `scheduler_tick_seconds`（默认 10s）、`timezone`（默认 `Asia/Shanghai`，影响时间戳与 cron 解释）。
  详见 `docs/specs/M10-scheduler.md`。

**草稿 / 正式版与后端权威编辑（default-return-param-names 已实现）：**
- `trees.status ∈ {draft, published}`，同一棵树只有一份文档，不存在“正式版+草稿副本”。
- `POST /api/trees/drafts` 新建草稿（临时名 `未命名-<时间戳>` + 空树）；首次
  `POST /api/trees/{id}/save` 校验、改名/描述并转 `published`。
- 行为树元数据：除 `name` 外支持可选 `description`（自由文本，不进入 YAML）；列表/详情返回，编辑器「树信息」可编辑，保存时持久化。
- 对 `published` 的任何编辑命令立即把同一条记录转为 `draft`；`draft` 不可执行（409）。
- `ref` 只允许引用 `published` 文档；目标为 draft 时校验失败（`ref.missing_doc`，提示尚未保存为正式版）。
- 命令式编辑：`POST /api/trees/{id}/commands`，支持 `add_node` / `delete_node` /
  `update_node` / `update_doc` / `set_slot` / `detach_slot`；后端生成节点 id、补默认接收名/类型、
  实现删除/槽位语义，返回完整文档。前端只负责渲染与提交命令。
- `POST /api/trees/{id}/save` 执行完整清晰度校验；失败 422 且保持 draft。
- **状态轮询变量序列化**：`GET /api/runs/{id}/state` 的 `variables[].value` 必须 JSON 安全 —— 标量原样、`PageRef` 转 `{page_id,url}`、其他对象（如 `SSHConnection`）转 `str` 截断，避免 generics/插件对象变量导致 500。
- **截断提示**：上述变量条目同时返回 `truncated: bool` 与 `full_length: int|null`；超长值被截断时前端黑板 SHALL 显示完整长度提示。
- 迁移脚本 `scripts.migrate_default_return_param_names`：ASCII 改名、typed outputs、默认接收名、
  published 状态、清空 experiences；不改 `runs.content_snapshot`。
```

### 12.5 前端行为树的复合节点视图

**用户看到的始终是含复合节点的行为树，引擎执行的是基础节点**：

```
前端视角 (用户看到):      后端执行 (引擎看到):
  行为树文档 (含复合节点)     行为树对象 (纯基础节点)
    Step / Branch /           Sequence(Action+Condition) /
    LoopUntil / Retry...      Selector / Repeat...
         │                           ▲
         │ 保存为文档                 │ M2 解析时展开 (§4.3)
         ▼                           │
  行为树文档 (含语法糖) ── 展开 ──▶ 基础节点行为树

用户始终看到复合节点 (可读性好)
引擎始终执行基础节点 (确定性)
```

**清晰度校验位置**：
- 后端保存时校验一次（草稿允许未通过校验；保存失败保持草稿）
- 后端执行前再校验一次（确保可执行）

### 12.6 依赖关系图

```
引擎核心:    M0 LLM ─┐
            M1 解析 ─┼─► M4 叶子 ──► M5 编排器 ──► M6 报告
            M2 变量 ─┘      │              │
                           │ 分发          │ 注册
插件框架:    M3 插件框架 ◄──┴──────────────┘
                ▲
                │ 加载
插件集:      M7 插件集（browser/compute/ssh/file/http/vars/transform + 自定义）
                │
管理系统:    M8 管理后端 ◄── M9 前端 UI
            (内嵌引擎 + 插件 API)
                ▲
                │ 执行入口/完成回调
自动调度:    M10 定时调度
```

### 12.7 实施顺序

```
1. 引擎核心基础: M0 / M1 / M2 / M3（可并行）
2. 插件集: M7（依赖 M3）
3. 叶子/编排/报告: M4 / M5 / M6
4. 管理系统: M8 / M9（依赖引擎 + 插件）
5. 自动调度: M10（依赖 M8 执行入口 + M9 页面）
```



---

## 13. 自定义插件开发指南

自定义插件为行为树扩展**能力**（可调用函数），与预置插件（浏览器 / 计算 / SSH / 文件）同机制：插件只返回值、不写变量；变量写入由引擎落笔。

### 13.1 形态与约束

- **单文件 Python 脚本**，源码保存在系统（DB），在「插件管理」页编写。
- **仅可使用 Python 标准库**；不 import 其他插件 / `common` / 三方库。
- **直接使用内置注入的名字** `PluginBase` / `engine_function` / `FunctionResult`（无需 import `autobranch`）。
- 插件名：小写字母 / 数字 / `_` / `-`，且**不得与预置插件同名**（browser/compute/ssh/file/http/vars/transform）。
- 自定义类型：实现 `custom_types` 属性返回 `{token: Python 类}`；token 全局唯一，不能覆盖核心类型；注册后可在树 inputs/outputs/ref returns 与函数 returns 中使用，`GET /api/types` / 插件管理页可见。

### 13.2 插件模板

```python
class MyPlugin(PluginBase):
    name = "my_plugin"           # 插件名（须与提交名一致）
    description = "我的自定义插件"  # 能力说明（供能力概览 / 管理页）

    @engine_function(
        name="hello",             # 插件内函数名（全名 my_plugin.hello；跨插件可同名）
        description="返回问候语",  # 函数说明（供 LLM 工具 schema）
        parameters={
            "type": "object",
            "properties": {"who": {"type": "string", "description": "问候对象"}},
            "required": ["who"],
        },
        returns={"message": "str"},  # 返回参数名 → 类型（FunctionCall 按此回收）
        output_param=None,         # 产出型工具：变量目标参数名（None=非产出型）
    )
    def hello(self, who="world"):
        return f"hello {who}"

plugin = MyPlugin()    # 必须以 plugin 变量导出实例
```

### 13.3 函数要点

- **`@engine_function` 显式注册用户与 LLM 均可见的函数**；`@llm_function` 注册**仅 LLM 可见**的技术性函数；未标注的函数 / 类不注册。
  ```python
  @llm_function(name="inspect", description="仅供 LLM 的内部能力")
  def inspect(self): ...
  ```
- **只返回值、不写变量**：可返回裸值（str / int / list…）或 `FunctionResult`（携带报告附加信息）。
- **产出型工具**（`output_param` 声明变量目标参数名，如 `"target"`）：LLM 调用时填该参数为目标变量名，引擎把返回值按节点 `NewParam.名[:类型]` 声明类型 **coerce** 后写入该变量；目标须在声明集内。
- **多返回值**：`returns` 声明 `{返回参数名: 类型}` 映射；FunctionCall 节点按序回收进接收名，类型来自该声明（用户只改名称）。

### 13.4 在「插件管理」页新增

1. 打开「插件管理」页 → 新增插件。
2. 填插件名 + 源码（Python 编辑器）。
3. 保存 → 后端校验（语法 + 仅标准库 + 可加载），失败返回**行号 / 列号 / 类型 / 约束**错误；通过即**保存并重载生效**。
4. 列表出现自定义徽标与函数名；内置插件只读（可查看源码）。

### 13.5 在行为树中使用

**FunctionCall 节点**（确定性调用，不经 LLM）：

```yaml
tree: 问候示例
nodes:
  n1: {type: Root, body: n2}
  n2: {type: Sequence, actions: [n3]}
  n3:
    type: FunctionCall
    function: hello
    args: [世界]            # 本树裸变量名或字面量，按序对应函数入参
    returns:
      问候: str              # 接收名 → 类型（按序对应函数多返回值）
root: n1
```

**Action / Condition 叶子**（LLM 驱动）：LLM 经 `use_capability` 加载插件能力后调用其函数（两级能力选择）。

### 13.6 完整示例：可求和的计算插件

```python
class MyCalcPlugin(PluginBase):
    name = "my_calc"
    description = "我的计算插件：加法 / 求和"

    @engine_function(
        name="my_add",
        description="两个数相加",
        parameters={
            "type": "object",
            "properties": {
                "a": {"type": "number", "description": "加数 a"},
                "b": {"type": "number", "description": "加数 b"},
            },
            "required": ["a", "b"],
        },
        returns={"result": "float"},
    )
    def my_add(self, a, b):
        return a + b

    @engine_function(
        name="my_sum",
        description="对数值列表求和",
        parameters={
            "type": "object",
            "properties": {
                "values": {"type": "array", "items": {"type": "number"}, "description": "数值列表"},
            },
            "required": ["values"],
        },
        returns={"total": "float"},
    )
    def my_sum(self, values):
        return sum(values)

plugin = MyCalcPlugin()
```

### 13.7 插件模块化扩展（可选）

插件除函数外，还可实现以下可选能力（默认空实现）：

- `register_routes(app)`：插件级 REST API，前缀 `/api/plugins/{name}/`；
- `register_models(Base)`：插件表（前缀 `plugin_{name}_`），启动时在 `create_all` 前注册；
- `frontend_manifest`：插件前端页面清单，页面从插件列表进入，不加入全局导航；
- `storage_dir`：插件数据目录（相对插件目录），由 `init` 创建；
- `config_schema` / `get_config` / `set_config`：配置声明与读写，持久化到 `plugins.config`；
- `release()`：释放资源。

> 纯函数插件无需实现任何扩展，保持向后兼容。前端插件页面组件需位于 `frontend/src/features/`，由组件名静态映射加载；自定义插件暂不支持前端页面。

### 13.8 约束与限制

- 仅标准库；不提供依赖自动识别 / 安装（需要三方库请作为预置插件由开发者提前安装）。
- 删除插件**不修改**行为树中的 FunctionCall 引用；删除期间校验报告未知函数，重新注册同名插件后恢复。
- 自定义插件由开发者 / 管理员编写；对普通行为树用户只读。

---

*本文档为 v2.0（能力插件化重构）契约，供进一步讨论修订。*


### SSH 会话池

SSH 插件 SHALL 按连接参数（host/port/user/认证摘要/proxy/jump/become）缓存会话；`create_session` 命中时增加引用计数，`close_session` 递减，归零才关闭。缓存 key 不保存明文密码；jump shell 的并发命令 SHALL 串行化。`release` 清理全部池会话。引用计数按 `create_session` 成功次数计算：每次成功调用必须对应一次 `close_session`；手工广播同一个 `SSHConnection` 不会增加引用计数，不能由多个消费者各自关闭。`become={user?,pwd?,method?}` 在登录后切换用户；密码仅用于 PTY 输入，不进入命令行或缓存 key 明文。
