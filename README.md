# colab-gpu

让 Codex、Claude Code 等编程助手在 Google Colab 上运行长耗时任务。项目源码留在本机，计算在远端运行时后台执行；连接中断后按作业名查询进度，并将已完成的文件取回本机。

[版本边界](#版本与分支边界) · [快速开始](#快速开始) · [双路线接入](#第一次运行) · [断线恢复](#断线后从哪里继续) · [本地验证](#本地验证) · [来源与贡献](#来源与贡献) · [English](https://github.com/JamesDimachkie/colab-gpu/blob/4e8e234/README.md)

**为什么需要这套流程？** 编程助手调用远程工具时常遇到客户端超时断连、每分钟调用限流、运行时文件令牌一小时过期，以及任务结束后实例忘记关闭持续扣费。在上游 2026-12-04 的[实测记录](docs/live-runs.md)中，断连后的 3,000 帧渲染由第二个助手凭笔记接手并在真实令牌过期后完成；在扩展分支的[400 文件回环测试][files-test]中，下载到第 10 个文件时令牌过期，换令牌重跑同一条 `sync` 会跳过已完成的 10 个文件并取回剩余 390 个。

## 版本与分支边界

本仓库 Fork 自 [JamesDimachkie/colab-gpu](https://github.com/JamesDimachkie/colab-gpu)（基准提交 `4e8e234`）。默认分支与扩展开发分支的交付内容不同，请按需获取：

| 分支 | 状态 | 包含内容 | 适用场景 |
| --- | --- | --- | --- |
| [`main`](https://github.com/Gankidea/colab-gpu/tree/main)（默认） | 已发布（上游基线） | 托管 MCP 桥接、文件传输、Linux 后台作业、烟雾渲染与 82 项基础测试；不含安装器、浏览器路线与离线走查 | 直接沿用上游基线，或手动复制 `skills/colab-gpu` 使用托管 Colab MCP |
| [`codex/local-colab`][branch] | 开发分支（Fork 扩展） | 在上游基线上新增多客户端安装与回滚、双 MCP 接入文档、令牌过期与并发通知加固，以及 136 项离线测试 | 需要多客户端共享安装、双 MCP 路线指引或离线全流程验证 |

> 早期开发分支 [`feat/hardening-dual-mcp-cross-harness`](https://github.com/Gankidea/colab-gpu/tree/feat/hardening-dual-mcp-cross-harness) 的改动已全部合入 [`codex/local-colab`][branch]，后者在其上补充了恢复加固与回归测试。

## 快速开始

### 方式一：直接使用默认分支 `main`（本仓库当前分支）

前置条件：Git、Python 3.7+（本机脚本仅用标准库；视频检查环节才需要 `ffmpeg`）。

```sh
git clone https://github.com/Gankidea/colab-gpu.git
cd colab-gpu
python3 -B .github/scripts/check_skill.py
```

输出 `PASS: colab-gpu skill validation succeeded.` 表示 Skill 结构与脱敏检查通过。随后将 [`skills/colab-gpu`](skills/colab-gpu) 目录复制到你的客户端技能目录（如 `~/.claude/skills/colab-gpu` 或 `~/.agents/skills/colab-gpu`），再按 [`docs/connect.md`](docs/connect.md) 配置托管 Colab MCP 桥接。

### 方式二：在扩展分支 `codex/local-colab` 跑零账号离线走查

前置条件：Git、Python 3.9+、本机回环网络，**无需 Google 账号、gcloud 或 GPU**。Windows 可将 `python3` 换成 `python`。

```sh
git clone --branch codex/local-colab --single-branch https://github.com/Gankidea/colab-gpu.git
cd colab-gpu
python3 -B tests/test_workflow.py
```

看到 `OK` 代表[离线走查][walk]通过：脚本在临时目录中安装 Skill、连接本机回环模拟服务、计算 `sum(i*i for i in range(101))`、下载结果并校验 `338350` 的 SHA-256，随后删除模拟实例、核对存量资源清单并卸载临时副本。

## 多客户端安装与回滚（`codex/local-colab` 分支）

以下安装器命令需在 [`codex/local-colab`][branch] 分支根目录执行（默认分支 `main` 不含 `install_skill.py`）。支持 `agents`、`gemini`、`claude`、`codex`、`dsh`、`workbuddy`、`cursor`、`windsurf` 八种目录布局。

```sh
# 1. 先预览目标路径，不写入文件（单客户端可改为 --targets codex 或 claude）
python3 -B skills/colab-gpu/scripts/install_skill.py --targets codex,claude --dry-run

# 2. 确认路径后正式安装（默认写入 ~/.codex/skills/colab-gpu 与 ~/.claude/skills/colab-gpu）
python3 -B skills/colab-gpu/scripts/install_skill.py --targets codex,claude

# 3. 检查本机安装文件与配置线索
python3 -B skills/colab-gpu/scripts/install_skill.py --targets codex,claude --doctor
```

安装与变更边界：

- **链接与复制模式**：macOS 与 Linux 默认使用符号链接指向同一份源码（移动仓库会使链接失效）；Windows 默认复制并写入 SHA-256 清单。
- **升级与保护**：共享链接随源码更新，但常驻 MCP 桥接需重启；复制模式会先核对清单，遇到未知文件或手工修改时停止覆盖。
- **备份、回滚与卸载**：确认需要覆盖时加 `--force`（会先将旧目标备份至相邻 `.colab-gpu-backup-*/previous`）；`--rollback` 恢复最近一次安装备份；`--repair` 修复指向当前源码的断链；`--uninstall` 仅清理通过归属校验的安装目录。建议操作前都先加 `--dry-run` 预览，完整排障见[操作手册][ops]。

### 区分四个验收阶段

安装或连接排障时，应把以下四个阶段分开确认，前一阶段通过**不能**推导后一阶段可用：

| 阶段 | 检查方式 | 通过标志 | 尚不能证明 |
| --- | --- | --- | --- |
| 1. 技能已安装 | 复制目录或执行 `install_skill.py --doctor` | 目标目录含 `SKILL.md` 与脚本文件 | 客户端已加载该技能或 MCP 已连通 |
| 2. 客户端已识别 | 重开会话，询问助手已加载的技能 | 助手列出 `colab-gpu` | MCP 工具可被调用 |
| 3. 工具能调用 | 执行 `colab_mcp_bridge.py --check` 或在会话调用 `list_runtime_specs` | 输出 `CONNECTED` 或返回规格清单（不扣费） | 当前一定能分到 GPU 或任务能跑通 |
| 4. 真实任务完成 | 在获准运行时执行计算/渲染并取回产物 | 退出码为 `0`、本机 SHA-256 一致、资源已确认释放 | 跨账号、跨套餐或长期稳定性 |

## 第一次运行

根据任务形态选择 MCP 接入路线：

| 路线 | 对应实现 | 所在分支 | 前置准备 | 适用场景与主要边界 |
| --- | --- | --- | --- | --- |
| 托管 Colab MCP | 仓库内 [`colab_mcp_bridge.py`](skills/colab-gpu/scripts/colab_mcp_bridge.py) | `main` 与 `codex/local-colab` | `gcloud` 应用默认凭据、已启用 `colaboratory.googleapis.com` 的 GCP 项目、Colab 额度 | 适合批量传文件与后台长任务。重跑 `gcloud auth application-default login` 会覆盖已有 ADC 凭据，执行前请先核对 |
| 浏览器 Notebook MCP | 外部 [`googlecolab/colab-mcp`](https://github.com/googlecolab/colab-mcp) | 指南位于 [`codex/local-colab`][connect] | `uvx`、已登录目标账号的 Chrome/Edge、支持 `notifications/tools/list_changed` 的客户端 | 适合在浏览器标签页内交互调试。若只看到连接入口，需确认动态解锁了 `get_cells`/`run_code_cell`，避免重复打开标签页 |

检查托管桥接连通性（该命令不创建实例，也不消耗算力额度）：

```sh
python3 -B skills/colab-gpu/scripts/colab_mcp_bridge.py --check
```

看到 `CONNECTED` 表示凭据与项目可查询可用规格。`main` 的托管配置见 [`docs/connect.md`](docs/connect.md)，含双路线的详细客户端配置见 [`codex/local-colab` 连接指南][connect]。

### 在获准的托管运行时跑一次可核对任务

开始前先与助手约定四件事：允许尝试的 GPU、排队等待上限、运行时最长存活时间、以及结束（含失败）时是否删除运行时。

> 将 `colab_job.py` 上传到 `/content`，用作业名 `check1` 计算 0 到 100 的整数平方和。若中途重连，先查同名作业状态。确认退出码为 0 后把日志下载到本机并比对两端 SHA-256，最后报告结果与运行时清单。

远端 `/content` 中启动与复查作业：

```sh
python colab_job.py start check1 -- python -c "print(sum(i*i for i in range(101)))"
python colab_job.py status check1
```

确认输出 `ended with exit code 0` 与 `338350` 后，在本机将 `RUNTIME_NAME` 替换为实际运行时全名（如 `runtimes/r-...`）取回日志：

```sh
python3 skills/colab-gpu/scripts/colab_files.py --runtime RUNTIME_NAME get content/jobs/check1/log ./check1.log
```

若要完整验证 GPU OpenGL 渲染与编码链路，可按 [`skills/colab-gpu/REFERENCE.md`](skills/colab-gpu/REFERENCE.md#smoke-test) 执行 `smoke_render.py` 烟雾测试（仅视频编码与校验阶段需要 `ffmpeg`）。

## 架构与数据边界

调用链路分为三层，目的是把大文件、长耗时与易断连的对话会话解耦：

1. **控制面（本地客户端 -> MCP 桥接 -> Colab API）**：`colab_mcp_bridge.py` 读取本机 `gcloud` 凭据并在内存中按小时续期，将短小的控制调用转发至 `colaboratory.googleapis.com`；每条 `execute_code` 保持在 1 分钟内以避开客户端超时与每分钟约 7 次的调用限流。
2. **执行面（远端运行时 `colab_job.py`）**：将耗时任务独立成后台进程组并落盘 `jobs/<name>/{log,pid,cmd,exit}`，使会话断连或 600 秒调用截断不影响计算。
3. **数据面（本机 `colab_files.py` -> 运行时文件代理）**：用同一份本机凭据换取运行时地址与短期令牌，直接上传、下载或 `sync` 目录，避免大文件或令牌经过对话上下文。

安全、凭据与计费边界：

- **运行时令牌可见性**：`create_runtime`、`get_runtime`、`list_runtimes` 的原始返回包含约 1 小时有效的运行时令牌。切勿将原始响应写入笔记、提交记录或公开日志；详见 [`SECURITY.md`](SECURITY.md)。
- **撤销凭据的影响**：执行 `gcloud auth application-default revoke` 会连带撤销同一 Google 客户端下的其他本机登录，详见 [`docs/connect.md`](docs/connect.md)。
- **持续计费与清理**：关闭浏览器标签页或停止作业**不会**停止运行时计费。无论成功、失败或取消，都应核对 `list_runtimes`，仅删除本次获准清理的实例并再次确认；达到时间或预算上限时优先按约定释放资源。

## 断线后从哪里继续

| 异常现象 | 底层机制与原因 | 恢复步骤 |
| --- | --- | --- |
| 启动请求超时、没有回音 | [`colab_job.py`](skills/colab-gpu/scripts/colab_job.py) 通过原子创建作业目录认领作业名，重发同名 `start` 不会重复启动 | 直接执行 `python colab_job.py status <name>`；若提示目录已建但无 PID，先查日志确认启动中断后再换新作业名 |
| 文件传输返回 404 或退出码 `3` | 运行时代理在路径缺失与令牌过期时都会返回 404；[`colab_files.py`](skills/colab-gpu/scripts/colab_files.py) 会探测根目录加以区分 | 使用 `--runtime` 时脚本会自动换新令牌；使用 `--from` 手动令牌时退出码 `3` 表示过期，重新保存 `get_runtime` 结果后重跑。在 [`codex/local-colab`][files] 中，网络探测失败会明确退出码 `1`，先恢复网络再重试 |
| 传输中断或文件大小一致但内容存疑 | `sync` 默认按大小与修改时间跳过已落盘文件，并自动忽略 `.tmp`/`.part` 未完成产物 | 重跑 `sync` 会继续拉取剩余文件；在 [`codex/local-colab`][files] 中可加 `sync --force` 强制重取，关键产物最终以两端 SHA-256 比对为准 |
| `colab_files.py` 报 TLS 错误但 `execute_code` 正常 | 本机网络过滤器拦截了该 `*.prod.r.colab.dev` 运行时地址 | 不要绕过过滤器；按授权删除当前运行时后重新申请新实例以获取新地址 |

## 本地验证

在仓库根目录执行结构与离线单元测试（均为本机回环模拟，不修改真实客户端目录，不创建云端实例）：

```sh
python3 -B .github/scripts/check_skill.py
python3 -B -m unittest discover -s tests -p 'test_*.py'
```

- **默认分支 `main`**：运行 3 个测试文件（共 82 项，其中 15 项进程组作业测试需要 Linux，在 macOS/Windows 自动跳过）。若本机开启了系统 HTTP 代理，运行 `main` 的桥接测试前需清除代理环境变量（如 `NO_PROXY='*'`）以免拦截本机回环端口。
- **扩展分支 `codex/local-colab`**：运行 6 个测试文件（共 136 项，其中 18 项 Linux 作业测试在非 Linux 跳过；桥接测试已对回环地址绕过系统代理）。完整验证矩阵与 Codex CLI / Claude Code 隔离走查记录见[验收记录][checks]。
- **未覆盖范围**：免费版 Colab、H100、浏览器 Notebook MCP 的真实单元格执行、除 Codex CLI 与 Claude Code 外的其余客户端新会话识别，以及扩展分支上的真实 GPU 计费与云端释放（上游 2026-12-04 实测见 [`docs/live-runs.md`](docs/live-runs.md)）。

## 来源与贡献

本仓库 Fork 自 James Dimachkie 的 [colab-gpu](https://github.com/JamesDimachkie/colab-gpu)，沿用 [Apache-2.0](LICENSE) 许可证。Skill 核心七步流程、托管桥接、Linux 后台作业、文件传输、烟雾渲染与 [2026-12-04 实测记录](docs/live-runs.md) 均来自上游作者；Gankidea 在 [`codex/local-colab`][branch] 分支中扩展了[多客户端安装与回滚][installer]、[双 MCP 接入指南][connect]、[运维与恢复手册][ops]，并补充了令牌过期追踪、作业退出码保留与[并发通知回归测试][bridge-test]。

[完整分支差异][diff] · [Skill 流程](skills/colab-gpu/SKILL.md) · [参考手册](skills/colab-gpu/REFERENCE.md) · [贡献指南](CONTRIBUTING.md) · [安全说明](SECURITY.md) · [变更记录](CHANGELOG.md)

[branch]: https://github.com/Gankidea/colab-gpu/tree/codex/local-colab
[diff]: https://github.com/Gankidea/colab-gpu/compare/4e8e234a411396dc93d0201f92ee3156722e289d...codex/local-colab
[connect]: https://github.com/Gankidea/colab-gpu/blob/codex/local-colab/docs/connect.md
[ops]: https://github.com/Gankidea/colab-gpu/blob/codex/local-colab/docs/operations.md
[checks]: https://github.com/Gankidea/colab-gpu/blob/codex/local-colab/docs/verification.md
[walk]: https://github.com/Gankidea/colab-gpu/blob/codex/local-colab/tests/test_workflow.py
[files-test]: https://github.com/Gankidea/colab-gpu/blob/codex/local-colab/tests/test_colab_files.py
[bridge-test]: https://github.com/Gankidea/colab-gpu/blob/codex/local-colab/tests/test_colab_mcp_bridge.py
[installer]: https://github.com/Gankidea/colab-gpu/blob/codex/local-colab/skills/colab-gpu/scripts/install_skill.py
[files]: https://github.com/Gankidea/colab-gpu/blob/codex/local-colab/skills/colab-gpu/scripts/colab_files.py
