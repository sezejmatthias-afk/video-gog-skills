# 本机与 MCP

通过 PATH 或已确认的程序路径定位 Blender。使用前确认实际安装版本、源文件和目标目录。示例按 Blender 5.3 编写，节点类型和插槽名需与本机版本核对。将 `BLENDER_SKILL_DIR` 设为本技能的目录，供下方和其他参考页的 Python 示例使用。

## 选择执行方式

- 新建、继续已保存的文件或批量渲染，没有现场需求时直接使用独立后台。需要连接已打开的窗口时按 [技能入口](../SKILL.md) 的按需启动流程调用，成功且匹配目标可在独立场景或集合工作。
- 用户要求改当前窗口或选择时，经 MCP 的 `execute_blender_code` 运行以下只读检查。确认 `interactive`、路径、选择、模式和帧与请求一致。路径为空可能是未保存的新建项目，不能当成空场景。多个窗口时结合 `look` 核验目标。编辑模式关注实际正在编辑的对象和组件。
- 需要显示修改结果时用 `look` 核验。对复杂修改可使用 [另存副本](../scripts/revise.py) 的 `save_copy` 留存修改前的工作状态，把重渲染交给独立后台。检查副本是否包含当前编辑模式下的数据、未写盘贴图、依赖和缓存。后台编辑不会自动同步进用户正在操作的窗口。

```python
import runpy
import os
from pathlib import Path
state = runpy.run_path(str(Path(os.environ["BLENDER_SKILL_DIR"]) / "scripts" / "session_state.py"))
print(state["summary"]())
```

[现场检查脚本](../scripts/session_state.py) 仅读状态。若插件未连通，新建与明确的磁盘版本直接改用后台。依赖现场时先做不影响现场的工作，在确实缺少选中项或最新修改时再请用户保存或连接。连接中断后先查实际对象、材质和文件状态，避免重复操作。不要把后台检查的 `dirty` 和选中项当成现场。无需为一般建模改动用户的启动项、网络或插件设置。

需要展示多个模型时先查[窗口与内存](viewing.md)。只需验证数据或渲染时使用独立后台进程，按批次串行处理。

## 低显存短剧预演

在 4 GB 显存设备上做短剧分镜时，可从 Workbench、长边 640 像素、单任务串行和首中尾三帧开始。Video Gog 6.1 的逐镜模式默认至多 6 镜，处理失败时可缩至长边 384 像素再试一次。仅限预演。保留原工程和交付设定，先处理高面数、外链和大贴图。重开 .blend 检查相机、时间轴、骨架映射和动作变化。运动极值或接触点没有落在三帧时，另查关键帧或连续小样。操作工作台见[逐镜设置](../../short-drama-pipeline/references/shot-setup.md)。

## 后台命令

以下为各模块 PowerShell 示例共用的变量。路径按实际安装位置调整，工作区中间产物放在 `work/`。每个脚本在独立进程执行，检查退出码和实物。打开已有项目时文件名在 `-P` 前面，`--python-exit-code 1` 让脚本异常变成失败状态。

```powershell
# 以仓库根目录为例。先确认 PATH 中的 Blender 是目标版本。
$exe = (Get-Command blender -ErrorAction Stop).Source
$skill = (Resolve-Path -LiteralPath './skills/blender').Path
$env:BLENDER_SKILL_DIR = $skill
$scripts = Join-Path $skill 'scripts'
$src = 'work\source.blend'
$rev = 'work\revision.blend'
& $exe --version
```

新建任务用 `& $exe -b --factory-startup --python-exit-code 1 -P 'work\build.py'`，由任务脚本建立新场景。续改用 `& $exe -b --factory-startup --disable-autoexec $src --python-exit-code 1 -P 'work\edit.py'`，由脚本只改目标并写到新文件。依赖用户插件、外链库或缓存时，先查实际加载要求。独立进程的 `--factory-startup` 不应用到当前窗口。
