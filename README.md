# colab-gpu

让 Codex、Claude Code 等编程助手把任务交给 Google Colab。源码留在本机，长任务在远端运行。连接中断后，用作业名查进度，再把完成的文件取回来。

[快速开始](#快速开始) · [连接指南][connect] · [故障排查][ops] · [扩展差异][diff] · [English](https://github.com/JamesDimachkie/colab-gpu/blob/4e8e234/README.md)

**下载到第 10 个文件时令牌过期，剩下的 390 个怎么办？** 在 [400 个文件的回环测试][files-test] 中，换令牌后重跑同一条同步命令，助手跳过已完成的 10 个文件，取回其余 390 个。测试最后逐个比对文件内容。

## 快速开始

用 Python 3.9 或更高版本，在本机跑一次完整流程。只需要 Git、Python 标准库和本机回环网络，无需 Google 账号或 GPU。Windows 可将 `python3` 换成 `python`。

```sh
git clone --branch codex/local-colab --single-branch https://github.com/Gankidea/colab-gpu.git
cd colab-gpu
python3 -B tests/test_workflow.py
```

看到 `OK` 代表[离线走查][walk]通过。测试在临时目录安装 Skill，连接模拟服务，计算 `sum(i*i for i in range(101))`，下载结果文件并核对 `338350` 的 SHA-256。最后删除测试实例、核对原有资源清单并卸载临时副本。

### 先选版本

- [扩展版 codex/local-colab][branch] 包含上面的测试、跨客户端安装器、两种 MCP 接入指南及恢复改进。下文命令均在这个分支的仓库根目录执行。
- [默认分支 main](https://github.com/Gankidea/colab-gpu/tree/main) 保留上游的托管桥接、文件传输、Linux 作业与渲染流程。可直接阅读 [Skill](https://github.com/Gankidea/colab-gpu/blob/main/skills/colab-gpu/SKILL.md) 和 [托管连接说明](https://github.com/Gankidea/colab-gpu/blob/main/docs/connect.md)。该分支没有安装器和离线走查脚本。

## 在 Codex 和 Claude Code 上试用

先预览安装位置。只使用一个客户端时，把目标改为 `codex` 或 `claude`。

```sh
python3 -B skills/colab-gpu/scripts/install_skill.py --targets codex,claude --dry-run
```

确认目标后去掉 `--dry-run` 安装。默认位置为 `~/.codex/skills/colab-gpu` 和 `~/.claude/skills/colab-gpu`。macOS 和 Linux 默认链接到同一份源码，移动仓库会使链接失效。Windows 默认复制。

```sh
python3 -B skills/colab-gpu/scripts/install_skill.py --targets codex,claude --doctor
```

诊断只检查本机文件、命令和配置线索。新开会话确认能识别 `colab-gpu`，再按[连接指南][connect]注册 MCP 并检查工具列表。安装器支持八种目录布局，各客户端的实测范围见[验证矩阵][checks]。

**升级前先检查来源。** 共享链接随源码更新，常驻桥接需重启。复制版按清单检查改动，遇到未知文件先停下核对。`--force` 会备份并替换目标，`--rollback` 恢复安装备份。断链修复、源码回退和卸载步骤见[操作手册][ops]。

## 第一次运行

**想在笔记本里交互调试**，使用外部 [Google Colab MCP](https://github.com/googlecolab/colab-mcp)。准备 uvx、已登录的 Chrome 或 Edge，以及能刷新工具列表的本地客户端。确认账号和测试笔记本后连接。若只看到连接入口，先检查是否出现 `get_cells` 和 `run_code_cell`，避免重复打开标签页。

**想批量传文件、运行后台任务**，使用仓库内的[托管桥接][bridge]。准备 gcloud 个人应用默认凭据、已启用 Colab API 的 Google Cloud 项目和可用额度。重新登录会替换已有的应用默认凭据，请先核对当前配置。

```sh
python3 -B skills/colab-gpu/scripts/colab_mcp_bridge.py --check
```

`CONNECTED` 表示能够查询规格。要确认实际分配的设备，还需在获准的运行时检查 CUDA 张量所在设备或 OpenGL 渲染器。只有视频编码和检查环节需要 ffmpeg。

### 让助手跑一个可核对的任务

先约定设备、预算、等待上限、运行时限和清理权限。以下示例用于已授权的专用托管运行时。

> 将 colab_job.py 上传到 /content，用作业名 check1 计算 0 到 100 的整数平方和。重连时先查同名作业。确认退出码为 0，把日志下载到本机并比对两端 SHA-256。报告结果和运行时状态。

在远端 `/content` 中，助手可以用以下命令启动和复查作业。

```sh
python colab_job.py start check1 -- python -c "print(sum(i*i for i in range(101)))"
python colab_job.py status check1
```

看到 `ended with exit code 0` 和 `338350` 后，在本机将 `RUNTIME_NAME` 换成该运行时的完整名称。

```sh
python3 skills/colab-gpu/scripts/colab_files.py --runtime RUNTIME_NAME get content/jobs/check1/log ./check1.log
```

无论成功、失败还是取消，都要核对资源清单。只释放本次获准清理的资源，删除后再次确认。**关闭标签页或停止作业后，运行时仍可能消耗额度。** 工具响应可能包含运行时令牌，切勿把原始响应写进笔记、提交记录或公开日志。

## 断线后从哪里继续

- **启动请求没有回音**。[作业脚本][job]用目录原子创建来认领作业名。重发同名启动只查状态。目录存在但没有 PID 时先检查日志，确认启动中断后再换名运行。
- **文件服务返回 404**。[传输脚本][files]探测运行时根目录，区分文件消失、令牌过期和网络故障。手动令牌过期时退出码为 3。探测失败时退出码为 1，先恢复连接。
- **文件大小相同但内容可疑**。`sync` 默认按大小和可用的修改时间跳过文件。用 `sync --force` 强制重取，再比对 SHA-256。单次下载可在版本信息可靠时用 Range 恢复。重启进程会从头取未完成的文件。

## 本地验证

```sh
python3 -B .github/scripts/check_skill.py
python3 -B -m unittest discover -s tests -p 'test_*.py'
```

结构检查应显示 `PASS`，测试应显示 `OK`。进程组测试需要 Linux。Codex 和 Claude Code 的[本地验证][checks]使用真实客户端和模拟服务。真实 GPU、计费、浏览器单元格执行与云端释放需另行验证。

## 来源与贡献

本仓库 Fork 自 James Dimachkie 的 [colab-gpu](https://github.com/JamesDimachkie/colab-gpu)，沿用 [Apache 2.0](LICENSE)。托管桥接、作业管理、文件传输和[渲染实测](docs/live-runs.md)来自上游。Gankidea 在此基础上加入[多客户端安装与回滚][installer]、双路线指引，并改进令牌过期处理、作业校验和[并发通知测试][bridge-test]。

[完整差异][diff] · [使用参考][reference] · [贡献指南](CONTRIBUTING.md) · [安全反馈](SECURITY.md)

[branch]: https://github.com/Gankidea/colab-gpu/tree/codex/local-colab
[diff]: https://github.com/Gankidea/colab-gpu/compare/4e8e234a411396dc93d0201f92ee3156722e289d...ce2a39786566fe1b24181d5cd61b97b279ffc280
[connect]: https://github.com/Gankidea/colab-gpu/blob/ce2a39786566fe1b24181d5cd61b97b279ffc280/docs/connect.md
[ops]: https://github.com/Gankidea/colab-gpu/blob/ce2a39786566fe1b24181d5cd61b97b279ffc280/docs/operations.md
[checks]: https://github.com/Gankidea/colab-gpu/blob/ce2a39786566fe1b24181d5cd61b97b279ffc280/docs/verification.md
[walk]: https://github.com/Gankidea/colab-gpu/blob/ce2a39786566fe1b24181d5cd61b97b279ffc280/tests/test_workflow.py
[files-test]: https://github.com/Gankidea/colab-gpu/blob/ce2a39786566fe1b24181d5cd61b97b279ffc280/tests/test_colab_files.py
[bridge-test]: https://github.com/Gankidea/colab-gpu/blob/ce2a39786566fe1b24181d5cd61b97b279ffc280/tests/test_colab_mcp_bridge.py
[reference]: https://github.com/Gankidea/colab-gpu/blob/ce2a39786566fe1b24181d5cd61b97b279ffc280/skills/colab-gpu/REFERENCE.md
[installer]: https://github.com/Gankidea/colab-gpu/blob/ce2a39786566fe1b24181d5cd61b97b279ffc280/skills/colab-gpu/scripts/install_skill.py
[job]: https://github.com/Gankidea/colab-gpu/blob/ce2a39786566fe1b24181d5cd61b97b279ffc280/skills/colab-gpu/scripts/colab_job.py
[files]: https://github.com/Gankidea/colab-gpu/blob/ce2a39786566fe1b24181d5cd61b97b279ffc280/skills/colab-gpu/scripts/colab_files.py
[bridge]: https://github.com/Gankidea/colab-gpu/blob/ce2a39786566fe1b24181d5cd61b97b279ffc280/skills/colab-gpu/scripts/colab_mcp_bridge.py
