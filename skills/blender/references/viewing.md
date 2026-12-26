# 打开工程与内存检查

## 判断用户希望看到什么

- “全部给我看看”通常希望看到所有款式。优先复用已打开的正确总工程，展示同框总览和变体对照，指出可切换的场景。先核对总览实际列出的资产。隐藏的备选款需要单独展示，不能将总览中的数量当成全部资产数。
- “打开这份文件”按指定路径处理。“每个独立文件都打开”按明确要求逐个打开单件，只有用户也想看总工程时才把它加入队列。用户指定了窗口或当前选择时，按[现场检查](local.md)核实文件与未保存状态。不要重读已有现场、自动保存或关闭用户的窗口。
- 仅交付模型、批量出图或检查文件时无需启动可见窗口。分屏中的成图是已保存的快照，修改模型后需重渲。切换场景时固定的图像编辑器不会自动跟随机位，确认快照名称、版本、尺寸及对应关系。需要现场切换时按实际场景和图像数据名选取。在无法操控已有窗口时，可提供准确的场景名与相应成图。

## Windows 查看计划

[plan_views.ps1](../scripts/plan_views.ps1) 只读检查可用物理内存、虚拟内存、可见 Blender 窗口及可获得的 NVIDIA 显存读数，按完整文件路径去重。脚本本身不启动或关闭任何程序。变量见[本机命令](local.md)。把示例替换成已确认的交付路径，只传本次需要的文件。

```powershell
$master = 'work\双瓶交付\双瓶.blend'
$items = @('work\双瓶交付\青瓷.blend', 'work\双瓶交付\胭脂.blend')
$plan = & "$scripts\plan_views.ps1" -Master $master -Files $items
$plan | Format-List
# 仅在明确需要各单件窗口时改用下面的检查
# $plan = & "$scripts\plan_views.ps1" -Files $items -Separate
```

- 默认提供总工程时只建议总工程。单文件也可仅传 `-Files`。同时传 `-Master`、`-Files`、`-Separate` 才将两者一并排入。已打开的路径见 `AlreadyOpen`，其他路径见 `Pending`，`Next` 每次至多建议一个。标题可能省略路径、包含未保存标记或使用其他路径别名，启动前结合实际窗口确认。
- 默认保留总物理内存的约 10% 且至少 1536 MiB，每个新增窗口按现有最大 Blender 工作集的 1.25 倍且至少 1024 MiB 估算。可用 `-ReserveMiB` 和 `-WindowMiB` 按现场负载调整。显存列按设备列出，缺失即未知。容量估算只供安排批次，结合实际内存下降量、显存、贴图、渲染负载和窗口响应修正。避免同时触发多个高负荷渲染视图。
- `Decision` 为 `reuse` 或 `check-busy-window` 时先确认已有窗口。若容量紧张、`EstimateExceeded` 或 `preview-or-reuse`，优先使用总工程内切换、已渲染图或分批查看。用户明确要求独立窗口时保留其目标，按实测余量决定下一批，报告已开与待开项目。估算没有覆盖实际情况时可依据观测调整，避免把固定数值当作授权条件。

## 启动与复核

仅在用户要求打开且核对目标后运行。下面的命令每次只打开一个可见窗口。

```powershell
if ($plan.Next) {
    $target = (Resolve-Path -LiteralPath $plan.Next).Path
    $proc = Start-Process -FilePath $exe -ArgumentList ('"' + $target + '"') -WindowStyle Maximized -PassThru
}
```

等待加载。用 `Get-Process -Id $proc.Id` 查看实际标题、响应和工作集，必要时通过 MCP 或本次启动的 Blender 内部检查核实文件、场景、3D 区域和预览。每打开一个窗口后重新运行计划，内存读数稳定、窗口响应且已匹配目标后再开下一个。无法核实路径或启动超时时先排查，不重复启动。最终说明实际可见内容及未核实部分。
