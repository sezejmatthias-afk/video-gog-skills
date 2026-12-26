# Video Gog 项目入口与版本

## 从原项目继续

1. 启动已安装的 Video Gog，打开「导演 Agent」。默认可使用[本机导演页](http://127.0.0.1:8786/?agent=1)，端口已更改时跟随启动器。未安装工作台也可按本技能编写、修改和复核分镜。
2. 看左下角版本，按 F1 查询当前步骤。初次配置模型从「使用说明 → 模型配置教程」开始。需要核查服务归属时读取 `GET /api/health` 的 `app`、`build`、`root`、`project_root`。若未监听且本次任务需要操作项目，核对安装文件后从原入口启动。端口被其他程序占用时不要向其发送项目内容。安装目录下 `app/docs/README.md`、`AGENT-API.md` 及应用内使用说明对应本机版本。
3. 选择原项目和会话，确认项目 ID、修订 `rev`、集场、稳定镜号、选片 ID、锁定或已通过状态、待采纳候选和任务回执。名字相同不代表同一项目。选择剧本、旧讨论、图片或镜头范围会改变自动带入的历史。要找回原话用「查阅原文」，不要把其他项目或随手记自动拼进来。
4. 日常用「导演 Agent → 制作样片」或分镜页「改这里」。[逐镜改稿与三维预演](shot-setup.md) 说明如何用现有资产准备静帧。[导演制作指南](director-agent.md) 列出授权、对比和恢复路径。只做手工导入、审片和剪辑时也可使用原工作台入口。

6.1 的「制作授权」可以逐镜决定是否先跑 Blender。先用「本机模拟」核对制作方式与实际附件。在使用说明中搜索“逐镜”或“4 GB”，查看「逐镜选择 Blender 或 API」。重新打开工作台前先确认已保存输入。升级后用健康信息和左下角版本交叉核对。

## 技术操作的兼容 CLI

只在用户请求技术操作或需要现有控制入口时使用。`control.py` 的业务命令可能拉起本机服务。只核对语法可用 `--help`。`capabilities` 查询的是工作台通用能力。「能力清单」列出全部注册工具，「预览任务」列出本次许可范围。外部 CLI 生成方案只用本地 Mock。真实视频服务需在工作台核对授权。

```powershell
# 将 VIDEOGOG_HOME 指向工作台安装目录，使用工作台的 Python 环境。
if (-not $env:VIDEOGOG_HOME) { throw '请设置 VIDEOGOG_HOME' }
$dramaPython = (Get-Command python -ErrorAction Stop).Source
$dramaControl = Join-Path $env:VIDEOGOG_HOME 'control.py'
if (-not (Test-Path -LiteralPath $dramaControl -PathType Leaf)) { throw '未找到工作台 CLI' }
& $dramaPython -X utf8 $dramaControl --help
& $dramaPython -X utf8 $dramaControl import --help
& $dramaPython -X utf8 $dramaControl run --help
```

需要操作项目时先通过 `list` 选定授权项目，再用 `show` 读取其当前版本。以下各行是独立示例。`$projectId`、`$shotId` 和 `$sourceFile` 由当前项目与获准的本地素材确定。`$reviewedRev` 保存提出方案所依据的整数版本。

```powershell
$view = & $dramaPython -X utf8 $dramaControl show $projectId | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $null -eq $view.project.rev) { throw '无法取得项目修订' }
$reviewedRev = [int]$view.project.rev
```

| 用途 | 追加在 `& $dramaPython -X utf8 $dramaControl` 后的参数 |
| --- | --- |
| 读项目列表、工作台能力 | `list` 或 `capabilities` |
| 新建已获准的独立项目 | `create $title --brief-file $briefFile` |
| 单个已核对的 JSON 编辑 | `edit $projectId $patchFile`，JSON 内含原 `rev` |
| 导入源片 | `import $projectId $shotId video $sourceFile --rev $reviewedRev` |
| 单镜审片 | `run $projectId review --shot $shotId --rev $reviewedRev --wait` |
| 项目预览 | `run $projectId preview --rev $reviewedRev --wait` |
| 预览本机 Mock 方案 | `offer $projectId $shotId --instruction "推进放慢" --rev $reviewedRev` |
| 确认上述方案 | `commit $projectId $offerId --rev $reviewedRev`，确认方案与修订仍匹配后再执行 |
| 查已知任务 | `wait $projectId $taskId` |

**版本保护。** `import`、`run`、`offer`、`commit` 必须传 `--rev`。`edit` 从 JSON 读取整数，例如 `{"rev":12,"op":"shot","shot":"S03","fields":{"start_ms":200,"end_ms":3500}}` 仅适用于对应的 r12。写入后重新读取，核实对象、选片、区间和结果。冲突时比较用户修改与原意，不能刷新版本号后原样重发。不要将多条写操作串在同一个旧修订后面。等待超时先查原任务。

## 导入、剪辑和交付

- 同一镜头可导入 `video`、`first`、`last`、`voice`。全片 `music` 或 `master` 的镜号位置填 `-`。另有 `image`、`ambience`、`effect`。先核对任务归属与入出点，再检查绑定结果。
- `run` 可按需要选择 `animatic`、`preview`、`master` 或相应的 `episode-*` 任务。`review` 生成的静帧格适合找问题位置。核对运动、对白与接缝还要看连续片段并听声音。`qc`、`transcribe`、`enhance` 可能依赖本地模型，先检查运行约束。
- 剪映交换有 `package` 素材包、`draft` 草稿和 `inspect-draft` 检查。按所在版本核实草稿兼容性，必要时用导出 MP4 回传 `master`。交付需 48 kHz 而回传音轨为 44.1 kHz 时可用 `conform` 生成派生版本，再复检。`enhance` 为单镜精修，`2k` 为已有足够分辨率的选片合片。
- 导演「可编辑工程」ZIP 用「导入剪辑包」回到 Video Gog 的独立新项目。核对选片、剪辑点、对白与分轨。剪映交换、可编辑工程和项目全量备份用途各异。需要所有候选与历史时使用项目备份。重开导出文件后再交付，分享前核对包里的原始素材范围。
