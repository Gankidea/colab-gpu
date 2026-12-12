# colab-gpu · 给本地编程助手接上 Colab

项目留在本机，计算放到 Colab。跑一次长任务，除了拿到 GPU，还要知道进程是否仍在运行、产物有没有传完，以及计算资源何时释放。

[查看我的改动](https://github.com/Gankidea/colab-gpu/compare/4e8e234a411396dc93d0201f92ee3156722e289d...21822d84d1a1b818886bbe431275f452d009059b) · [扩展分支](https://github.com/Gankidea/colab-gpu/tree/feat/hardening-dual-mcp-cross-harness) · [English guide](https://github.com/Gankidea/colab-gpu/blob/4e8e234/README.md)

## 先选版本

本仓库 Fork 自 [JamesDimachkie/colab-gpu](https://github.com/JamesDimachkie/colab-gpu)。上游实现了托管连接、后台作业、文件传输和渲染验证。默认分支保留这套实现，使用方法见 [Skill](skills/colab-gpu/SKILL.md) 和 [连接说明](docs/connect.md)。

我的改动集中在 **`feat/hardening-dual-mcp-cross-harness`**，包括多客户端安装器、两种 MCP 接入方式的配置指引、作业 ID 校验和错误信息中的令牌处理。下面的安装命令适用于这个分支。

## 在 Codex 和 Claude Code 上试用

```sh
git clone --branch feat/hardening-dual-mcp-cross-harness --single-branch https://github.com/Gankidea/colab-gpu.git
cd colab-gpu
python3 skills/colab-gpu/scripts/install_skill.py --targets codex,claude --dry-run
```

若提示冲突，先核对现有安装来源。确认目标目录可用后，去掉 `--dry-run` 再执行。只使用一个客户端时保留对应名称即可。无法创建符号链接时可加 `--mode copy`。安装后新开会话，确认客户端能找到 `colab-gpu`。这一步只安装本地指引和脚本，连接 Colab 还要单独配置。

| 任务 | 连接方式 | 需要准备 |
| --- | --- | --- |
| 在已打开的笔记本里调试代码 | 浏览器 MCP，连接当前标签页 | Chrome 或 Edge、uvx、已登录的 Colab |
| 无浏览器运行批处理，按需创建和删除运行时 | 托管 MCP，通过本地桥接脚本调用 | gcloud 登录、启用 Colab API 的 Google Cloud 项目、可用计算额度 |

按[扩展分支连接指南](https://github.com/Gankidea/colab-gpu/blob/21822d84d1a1b818886bbe431275f452d009059b/docs/connect.md)选择其中一条。浏览器方案依赖标签页保持连接，托管方案支持直接传输文件和管理运行时。

## 第一次运行

1. 先约定可用的 GPU 型号、最长等待时间和运行时限。没有可用配额就停止。
2. 用小样本确认设备。训练时看框架识别的设备，渲染时还要看 OpenGL 实际使用的渲染器。
3. 长任务保留作业 ID，掉线重连后先查日志和退出状态，避免重复提交。
4. 下载并打开结果文件。无论作业成功还是失败，都到 Colab 的运行时管理页面确认本次申请的资源已释放。关闭标签页后仍可能消耗额度。

## 本地验证

```sh
python3 -B .github/scripts/check_skill.py
python3 -B -m unittest discover -s tests -p 'test_*.py'
```

这些检查覆盖本地脚本和模拟服务。真实设备、配额和计费需在自己的账户中核实。[上游运行记录](docs/live-runs.md)列出了原作者实测的场景。

[贡献指南](CONTRIBUTING.md) · [安全反馈](SECURITY.md) · [Apache 2.0](LICENSE)
