# 后台健康检查与磁盘保护

适用于 ImageLab 0.16.0 和 0.17.0 单机工作台。任务中心和 `GET /api/health` 都能读取当前工作区的 `worker_health`。HTTP 服务可以正常响应时，后台仍可能有步骤长时间没有进展。

## 怎么看

工作台启动后，可用 PowerShell 查看状态。

```powershell
$health = (Invoke-RestMethod -Uri 'http://127.0.0.1:8795/api/health').worker_health
$health | Select-Object status, issues, disk_available_mb, disk_reserve_mb, timeout_seconds
$health.lanes | ConvertTo-Json
```

四条图片队列分别负责 `render` 上传、生成或编辑、`annotations` 标注、`perception` 深度与分割、`digits` 数字复查。它们在同一工作区中跨数据包共享。每个步骤的 `heartbeat_age_seconds` 是距最近一次调度循环或执行检查点的秒数。心跳不含提示词、密钥或任务编号。

| 状态 | 解释 |
| --- | --- |
| `ok` | 已启动的队列未报告异常，磁盘空间正常。 |
| `inactive` | 没有活动的图片调度线程，例如仅打开了开发测试服务器。 |
| `degraded` | 需要查看 `issues` 和具体队列。 |

| 问题 | 处理建议 |
| --- | --- |
| `worker_stalled` | 队列超过阈值没有到达新检查点。先核实模型请求或本地推理是否仍在进行。大型推理可能长时间没有进度，服务只提示，不中止、不重新提交。 |
| `worker_down` | 线程意外退出。核实是否已有另一个实例接手，保留任务回执，按维护手册重启。 |
| `worker_recovering` | 调度器遇到存储或数据库等错误，正在尝试恢复。持续出现时检查目录权限、空闲空间和数据库。 |
| `low_disk` | 工作区所在卷可用空间不足。先备份并释放空间，已有任务会保留排队状态。 |
| `disk_unavailable` | 读取工作区存储容量失败。确认卷在线且目录可访问。 |

队列的 `starting`、`idle`、`busy` 分别表示正在启动、等待工作和处理任务。空闲也可能意味着队列被暂停或等待可用空间。`standby` 表示另一个进程持有该队列的执行锁。此时只读该进程的心跳文件时间，精度约为十秒，无法确认时返回空值。工作区正常运行时无需同时启动多个实例。

## 阈值与边界

| 环境变量 | 默认值 | 含义 |
| --- | --- | --- |
| `IMAGELAB_DISK_RESERVE_MB` | 512 MiB | 工作区可用空间低于该值时，推迟领取图片任务，并阻止新的视频分析和后台训练导出等共享资源步骤开始。最小 1 MiB。 |
| `IMAGELAB_WORKER_TIMEOUT_SECONDS` | 900 秒 | 无检查点告警阈值。最短 30 秒。 |

四条图片队列在等待空间恢复时每秒复查一次。系统不会自动删除数据、释放正在使用的资源名额或重发结果未知的模型请求。保护只在任务领取和资源准入时生效，不能保证运行中写入的剩余空间。提交文件、同步旧接口、远端视频生成和其他工具仍可能占用磁盘。逐帧视频分析使用共享资源准入，视频进度由自己的任务回执提供，不计入四条图片心跳。

## 离线回归

```powershell
python -m unittest tests.test_worker_health tests.test_resource_scheduler tests.test_job_scheduler tests.test_render_jobs
```

测试在隔离临时目录中启动 HTTP 服务，使用 SQLite、真实进程锁和模拟传感器。覆盖低空间阻塞与恢复、不可读卷、活动租约保留、心跳超时、异常退出、跨工作区隔离和跨进程交接。无需调用付费模型。
