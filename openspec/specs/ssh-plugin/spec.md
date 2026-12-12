# ssh-plugin Specification

## Purpose

SSH 能力插件：创建 / 关闭远程会话、在远程主机执行命令等；会话对象作为 `generics` 值在变量中传递。

## Requirements
### Requirement: SSH 会话与远程执行

系统 SHALL 通过 SSH 插件提供：创建会话、关闭会话、在远程主机执行命令等函数；会话对象 SHALL 作为 `generics` 值存储与传递，函数只返回值、不写变量。会话创建 SHALL 支持端口、密码/密钥、连接超时、SOCKS5 代理与 SSH 跳板机；有跳板机时 proxy 仅用于连接跳板机；跳板机到目标机 SHALL 在跳板机 PTY shell 中执行 `ssh` 命令（不使用 `direct-tcpip`，以兼容禁止通道转发的环境），目标认证 SHALL 使用密码 `pwd`。

`ssh_exec` 默认 SHALL 以非交互模式流式读取 stdout/stderr，等待 SSH 通道 exit-status 后返回 stdout/stderr/exit_code，非零退出码作为失败；交互模式（`interactive=true`）SHALL 使用 PTY，idle 超时后返回当前输出与 `channel_id`，并通过 `ssh_send`/`ssh_read`/`ssh_close_channel` 持续交互。

#### Scenario: 创建会话并执行命令
- **WHEN** 调用 `create_session(host='192.168.1.10', port=22, user='root', pwd='...')` 后调用 `ssh_exec(session, 'echo hi')`
- **THEN** 返回命令输出 `hi`

#### Scenario: 命令失败返回失败结果
- **WHEN** `ssh_exec` 执行的命令退出码非零或超时
- **THEN** 返回失败结果（含命令与退出码 / 超时原因）

#### Scenario: 显式关闭会话
- **WHEN** 调用 `close_session(session)`
- **THEN** 会话关闭

#### Scenario: 会话作为变量传递
- **WHEN** 创建会话返回会话对象
- **THEN** 该对象可存入变量、经 args / returns 传递给后续函数

#### Scenario: SOCKS5 代理
- **WHEN** `create_session` 传入 `proxy={host, port}`
- **THEN** SSH 连接经 SOCKS5 代理建立

#### Scenario: SSH 跳板机
- **WHEN** `create_session` 传入 `jump={host, user, ...}`
- **THEN** 先连接跳板机，在跳板机 shell 中执行 `ssh` 登录目标机，后续命令通过该 PTY shell 执行

#### Scenario: 交互式命令
- **WHEN** `ssh_exec(interactive=true)` 启动需要输入的命令
- **THEN** 返回当前输出与 channel_id；后续 `ssh_send` 写入输入、`ssh_read` 读取增量输出


### Requirement: SSH 文件平台互通与输出清洗

SSH 插件 SHALL 提供 `upload_file` / `download_file` 单文件互通，以及 `upload_dir` / `download_dir` 递归目录互通。直连模式 SHALL 使用 SFTP；跳板 shell 模式 SHALL 使用 base64（目录下载用 `find` 枚举）。SSH 命令/交互输出 SHALL 过滤 ANSI 转义序列；jump shell 非交互命令输出 SHALL 剔除末尾命令提示符行。

#### Scenario: 从平台上传
- **WHEN** 调用 `upload_file` 指定平台路径与远程路径
- **THEN** 平台文件内容上传到远程文件

#### Scenario: 下载到平台
- **WHEN** 调用 `download_file` 指定远程路径与平台路径
- **THEN** 远程文件写入文件管理平台

#### Scenario: 递归目录传输
- **WHEN** 调用 `upload_dir` / `download_dir`
- **THEN** 平台目录与远程目录递归同步，返回传输文件数

#### Scenario: ANSI 输出
- **WHEN** 远程命令输出包含颜色转义序列
- **THEN** 返回结果中不包含 ANSI 控制码


SSH `create_session` SHALL support `become={user?, pwd?, method?}`：登录后通过 `sudo -S su -` 或 `su -` 切换用户，并将会话的工作 shell 设为目标用户 shell；become 应参与会话池 key。


SSH 非交互命令退出后 SHALL 继续 drain stdout/stderr 缓冲，避免 exit-status 与数据事件乱序造成大输出截断。
