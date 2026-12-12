# colab-gpu · 给本地编程助手接上 Colab

让 Agent 在 Colab 执行计算，本机保留源码和可核验的结果。先选连接方式，再决定是否申请运行时。**断开会话、关闭标签页或停止作业都不能证明计费已结束。**

本项目 Fork 自 [JamesDimachkie/colab-gpu](https://github.com/JamesDimachkie/colab-gpu)，遵循 [Apache 2.0](LICENSE)。托管桥接、文件传输、Linux 作业和渲染流程来自上游。[历史实测](docs/live-runs.md)归原作者。Gankidea 的[扩展分支](https://github.com/Gankidea/colab-gpu/tree/feat/hardening-dual-mcp-cross-harness)加入多客户端安装、双路线指引和输入校验。本地候选版继续完善升级回滚、诊断、并发恢复和测试。远端 main 的 8e5b9db 没有安装器，扩展分支的 21822d8 没有本轮修复。上游 npx 安装命令也不会安装本候选版。

## 从这里开始

| 想做什么 | 选择 | 需要准备 |
| --- | --- | --- |
| 在指定的新笔记本里交互运行 | 浏览器 Notebook MCP | 本地客户端、uvx、已登录的 Chrome 或 Edge、外部 [colab-mcp](https://github.com/googlecolab/colab-mcp) |
| 后台批处理、直接传文件或管理运行时 | 托管 MCP | gcloud 个人应用默认凭据、启用 Colab API 的项目、可用额度 |
| 先验证本机流程 | 离线走查 | 本候选版源码和 Python，使用临时目录和回环服务 |

在含本版本的仓库根目录执行。目标 Python 3.9+，建议使用 3.12 或 3.14。Windows 将 python3 换成 python。安装、桥接、作业和传输只用标准库。可选渲染另需图形库，视频编码及检查才用 ffmpeg。

```sh
python3 -B tests/test_workflow.py
python3 -B skills/colab-gpu/scripts/install_skill.py --status
python3 -B skills/colab-gpu/scripts/install_skill.py --targets codex,claude --dry-run
```

新安装确认目标后去掉 `--dry-run`。只用一个客户端时保留对应名称。已有共享链接请直接运行 [诊断和升级流程](docs/operations.md)，无需重装。重开会话确认能找到 `colab-gpu`，再按[连接指南](docs/connect.md)单独注册 MCP，检查工具列表。

## 首次任务

1. 约定账号、允许的数据和设备、总预算、最长等待和运行时间、清理权限。没有授权只跑离线走查。
2. 在已确认的测试目标执行 `print(sum(i*i for i in range(101)))`，核对 `338350`。这只证明计算成功。训练另查实际张量设备，渲染检查 OpenGL 渲染器。
3. 长任务记录作业名和运行时 ID。重连先查状态、日志、退出码，取回产物并比对 SHA-256。
4. 成功、失败或取消后都要核对资源清单。只释放本次获准释放的资源。无法确认时报告 ID、可能继续计费和下一步。工具结果可能含运行时令牌，请勿分享原始记录。

[操作与排障](docs/operations.md) · [验证矩阵](docs/verification.md) · [Agent 指引](skills/colab-gpu/SKILL.md) · [English reference](skills/colab-gpu/REFERENCE.md) · [上游英文说明](https://github.com/JamesDimachkie/colab-gpu/blob/4e8e234/README.md) · [贡献](CONTRIBUTING.md) · [安全](SECURITY.md) · [变更](CHANGELOG.md)
