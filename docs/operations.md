# 安装、恢复与排障

从本版本仓库根目录运行。示例使用 macOS 或 Linux 的 shell。Windows 请使用 python 并直接填写脚本路径，默认复制。八种目录见 [Harness setup](../skills/colab-gpu/REFERENCE.md#harness-setup)。

```sh
I=skills/colab-gpu/scripts/install_skill.py
T=agents,gemini,claude,codex,dsh,workbuddy
python3 -B "$I" --status
python3 -B "$I" --targets "$T" --doctor
python3 -B "$I" --targets "$T" --mode symlink --dry-run
```

首次安装看清目标后去掉最后一行的 `--dry-run`。auto 包含 agents 和检测到配置目录的目标，all 会创建全部八处。链接不可用时普通安装会提示并转为复制。需要单一源码时逐个确认显示 linked。退出 1 时检查每行，其他目标可能已完成。doctor 只查本地文件、命令和配置关键词，候选可能来自注释或旧记录。实际注册以新会话工具列表和调用结果为准。

| 场景 | 处理 |
| --- | --- |
| 六处链接共享一个源码 | 在独立副本验收。记录当前提交，确认工作区干净，在原目录切换到已验收提交。回退用 git switch --detach 加原提交号，保留修复分支。无需逐个安装 |
| 断链 | 从正确源码运行 `python3 -B "$I" --targets codex --repair --dry-run`，检查后去掉预览。有效异源链接不自动修复 |
| 复制更新 | 从同一源码路径重复 `--mode copy`。按源、目标、目录和 SHA-256 清单检查。旧版无清单、用户修改、新增文件或异源目录都要先人工比对 |
| 迁移或恢复 | 仅确认需要时用 `--force`，先预览。旧对象保存在相邻的 .colab-gpu-backup-*/previous。用 `--rollback --dry-run` 查看最近备份，再执行回滚。它恢复安装对象，链接指向的源码版本由 Git 控制 |
| 切换中断 | 先运行 status 并检查相邻备份。普通切换异常自动尝试还原，断电或磁盘故障可能需手动恢复。不要并行修改同一目标。卸载只用 `--uninstall` 处理已确认归属的内容，先预览 |
| 变更生效 | 文档变更后重开会话或刷新技能缓存。脚本下次执行读取新文件。常驻桥接要重启对应 MCP。外部浏览器服务独立升级，记录 uvx 参数及已验证 Git 提交，回退时恢复原参数并重启。保留登录和其他配置 |

## 第一次运行与恢复

1. 运行 README 的离线走查，随后按[连接指南](connect.md)选择路线。托管端先核对账号权限、项目、工具和规格。浏览器端要能收到工具列表变化通知。未绑定、多个候选或目标不明时停止写入，确认新建测试标签和账号后再绑定。重连先检查工具、单元 ID 和已有输出，避免再次运行已提交的单元。
2. 在获准的专用 Linux 目录放入 colab_job.py。运行 `python colab_job.py start check1 -- python -c "print(sum(i*i for i in range(101)))"`，新连接运行 `python colab_job.py status check1`。核对 exit code 0 和日志 338350。无 PID 时重查，确认中断后才用新名字。非零退出看日志。取消用 `python colab_job.py stop check1`，再查进程。旧作业没有归属标记或 /proc 受限时会拒绝发送信号，人工核对实际进程和运行时。
3. 托管端在本机执行 `python3 skills/colab-gpu/scripts/colab_files.py --runtime RUNTIME_NAME get content/jobs/check1/log ./check1.log`，远端工作目录假设为 /content。浏览器端用已授权的导出方式。核对两端 SHA-256。目录 sync 默认按元数据跳过，必要时加 `--force`。保留 .<文件名>.colab-part 给下载器使用，避免多个进程同时写一个目标。单次调用可按 Range 恢复，重开进程从头取未完成文件。
4. 返回码 3 表示手动令牌过期，重新获取指定运行时信息。探测失败退出 1，先恢复网络再查，不据此判断文件丢失。Google 登录失效要由本人处理。429 等待配额恢复，5xx 或超时先查资源、作业和产物。创建和启动结果不明时禁止盲目重发。
5. 核对产物后关闭自己的会话。仅按授权删除本次资源，再次列出运行时或查浏览器管理页。无法复核就保留 ID 并报告可能计费。达到时间或预算上限按预先约定清理，即使仍有产物未取回。
