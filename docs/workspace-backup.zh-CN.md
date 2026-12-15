# ImageLab 工作区备份与恢复

适用于 Windows 单机工作台。可以先预估磁盘空间，在停服窗口复制工作区，核验后恢复到一个新位置。命令使用项目中的 Python 环境，在项目根目录运行。整个流程不调用模型，不启动工作台，也不修改桌面快捷方式或工作区配置。

## 备份范围

| 内容 | 处理方法 |
| --- | --- |
| runs | 递归复制任务、图像版本、人工审核、OCR、目标框、深度、分割、视频、缓存、模型回执和导入的数据包。保留空目录。跳过根目录的 .workspace.lock 运行锁。 |
| datasets | 复制 pairs.json、原始素材、各数据包和本地参考图。 |
| 训练发布 | 保留主工作区和各数据包内的 split-registry.sqlite3、training-exports 目录及其中的实际 ZIP 分卷。发布清单会和已登记的分区核对。 |
| 校验 | 每个文件记录字节数和 SHA-256。对 SQLite 文件及其 WAL 做独立副本检查，核对工作台数据库结构和记录数。 |
| 另行保存 | 外部目录中的文件、已下载到其他位置的导出包、程序安装文件及用户配置目录需要单独保管。此命令不会导出 Windows 凭据、文件系统权限或 NTFS 附加数据流。 |

请使用只允许授权人员访问的本地目录。工作区可能含图片、提示词、日志和未完成的模型请求。若把其他项目放进了 runs，这些目录也会被复制。保管好备份目录与独立保存的摘要，避免公开分享。

## 1. 只读容量预检

使用 0.16.0 或 0.17.0 Windows 便携版时，从解压目录打开 PowerShell，将下文的 `& $python -m game_edit.workspace_backup` 换成 `.\RAZERImageLab.exe workspace`。无需额外安装 Python。请用自己的绝对路径设置两个源目录。若一直使用随包示例，数据包路径是 `_internal\datasets`，请勿将整个安装目录作为源。

先核对实际路径。下例使用项目下的 runs 和 datasets，备份父目录 D:\ImageLab-Backups 需提前建好。新建的备份目录必须与源目录分开，不能放到另一个工作区或已有快照内。程序会拒绝符号链接、目录联接和特殊文件。

~~~powershell
$python = ".\.venv\Scripts\python.exe"
$runs = ".\runs"
$dataset = ".\datasets"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$backup = "D:\ImageLab-Backups\snapshot-$stamp"
& $python -m game_edit.workspace_backup plan --runs $runs --dataset $dataset $backup
if ($LASTEXITCODE -ne 0) { throw "请先核对目录和磁盘空间" }
~~~

plan 仅读取目录和文件大小，输出文件数、总字节数、预估所需空间、当前可用空间与 fits。此时可以继续使用工作台。备份时会再次核对容量。磁盘占用会随文件系统及其他进程变化，预估值留有临时文件和清单开销。

## 2. 停止写入并备份

等模型请求和导出任务结束，退出共用这个目录的所有工作台服务及批处理脚本。只关闭浏览器标签页时后台服务可能仍在运行。新版服务使用工作区锁。老版本启动器只能通过 .workbench-port 标记和本机服务身份辅助识别，须检查是否有其他端口仍在写入。

~~~powershell
$raw = & $python -m game_edit.workspace_backup backup --runs $runs --dataset $dataset $backup
if ($LASTEXITCODE -ne 0) { throw "备份未完成，保留原工作区" }
$result = $raw | ConvertFrom-Json
$digest = $result.manifest_sha256
$result | Format-List
~~~

将 manifest_sha256 另存到可信位置。程序会在目标盘的临时目录中逐文件写入并重新读取，检测复制期间发生的文件变化。校验成功后，整个目录才会一次性改名到目标位置。备份包含 runs、datasets、manifest.json 和 manifest.sha256。上一个版本保留的旧目录不会被覆盖。

如需定时执行，可把前两步保存为 PowerShell 脚本，使用 Windows 任务计划程序在维护窗口调用，起始目录设为项目根目录。请给每轮备份使用独立名称，记录退出码及摘要。代码 0 表示成功，非零表示预检、备份或校验未通过。遇到占用时应稍后重试，不要强行终止模型请求。

## 3. 只读核验与恢复演练

在同一个 PowerShell 会话中继续执行下列命令。若稍后核验，请先从独立记录中取回备份路径和摘要。verify 只读备份，数据库检查在系统临时目录内进行，需留出数据库复制空间。

~~~powershell
& $python -m game_edit.workspace_backup verify $backup --expected-sha256 $digest
if ($LASTEXITCODE -ne 0) { throw "快照未通过校验" }
$restored = "D:\ImageLab-Backups\drill-$stamp"
& $python -m game_edit.workspace_backup restore $backup $restored --expected-sha256 $digest
if ($LASTEXITCODE -ne 0) { throw "恢复未完成，请检查磁盘和清单" }
~~~

恢复会检查目录结构和每个文件的摘要，只向全新的目录发布 runs 和 datasets。清单里的路径不会直接用于写文件。自行修改的内容、额外文件、缺失文件、损坏的登记库都会阻止发布。只使用随包摘要可识别意外损坏，独立保存并比对摘要还可发现清单和摘要一起被替换的情况。

有队列或索引时可继续检查恢复副本。完全没有数据库的旧工作区可跳过这一步。

~~~powershell
& $python -m game_edit.jobs --runs "$restored\runs" check
if ($LASTEXITCODE -ne 0) { throw "请核查恢复后的数据库" }
~~~

演练可到此结束。若要正式切换，请先检查待办、暂停状态和未完成的远端请求。应用启动后会继续调度符合条件的待办，可能产生模型费用。核对无误后，退出旧服务，用恢复副本启动工作台，抽查历史任务、图像版本、已审核标签和训练分卷。确认恢复成功后，再更新原有启动配置中的 runs_dir 和 dataset。

~~~powershell
& $python -m game_edit.desktop --runs-dir "$restored\runs" --dataset "$restored\datasets" --port 8795
~~~

## 边界

这是离线全量快照，适合同一台机器上的本地文件系统。程序对运行中的工作台、前后两次扫描发现的变化和损坏的文件采取拒绝发布的策略。仍需停止其他写入进程。首次使用本命令前人工创建的备份目录可能采用其他清单格式，请按该备份附带的恢复说明操作。哈希校验确认内容与快照一致，图像与标签是否符合训练要求仍需通过工作台的质量检查。
