# 版本与局部修改

共用变量见 [本机执行](local.md)。下列例子按需执行，变更前和变更后用同版本脚本、同一帧和相同渲染配置。明确用户给的源文件优先，避免把工作区旧副本覆盖到用户的新版本上。

## 选取来源与留存历史

用 [versions.py](../scripts/versions.py) 列出同一名称下的历史，得到 SHA-256 和不冲突的新文件建议。它只读磁盘，接受明确的文件，或目录及可选的 `--family '项目名'`。仅将末尾的 `_v001`、`.v002` 等数字版本归为一组，按修改时间排列并显示最高编号。文件名包含不同方案名时分开处理。排除 `.blend1` 等备份及明显临时文件。若最高编号、最近修改、用户话语和已打开的文件不一致，结合预览和对象清单核对。没有充分依据时再问，不跨项目猜测。

```powershell
$plan = python -X utf8 "$scripts\versions.py" $src | ConvertFrom-Json
$src = $plan.source
$rev = $plan.next
& $exe -b --factory-startup $src --python-exit-code 1 -P "$scripts\inspect_blend.py" -- --report 'work\before.json'
```

## 改原款还是加一款

“把这个改成某色”按局部修改处理。“再来一款”“两种都留下”保留原款，按[系列建模与交付](series.md)新建独立变体。新增装饰只加入新款集合。先查当前修改发生在总工程、单件副本还是未保存窗口，另存的单件与总工程之间不会自动同步。要同步更新时只回填明确目标，并重渲引用该资产的机位。

## 小范围编辑

先列出直接目标、共享资源和保留项。只改颜色时不改对象名、控制器名、父级、顶点、时间线或相机。配色可以写在新材质的名称、节点标签或自定义属性中。只改一个实例时，先查使用同一对象、网格、材质、节点组、贴图和动作的其他实例。一个对象链接到多个场景时，场景间通常会共享变化。若只改特定镜头，需要有意隔离该对象或使用合适的场景覆盖。

以下为后台编辑脚本中的片段。按真实对象名、插槽与节点修改，用变量传入新文件路径和来源校验值。若所有使用者都应一起变更，直接编辑正确的材质，避免无意义复制。

```python
import runpy, bpy
import os
from pathlib import Path
edit = runpy.run_path(str(Path(os.environ["BLENDER_SKILL_DIR"]) / "scripts" / "revise.py"))
mat = edit["isolate_material"](targets, slot=0, name="独立色板", nested=True)
# 调整复制后的节点，保留原有纹理和输入连接。
edit["save_copy"](out_path, baseline_sha256=source_hash)
```

[revise.py](../scripts/revise.py) 对同一材质和同一插槽的一组对象创建独立材质，使用对象级指派，保留共享网格。可递归复制节点组。它不会复制被引用的图像、动作和对象。若需改像素、驱动器、外链或形态键，单独核实其所有者和可编辑性。另存时不会切换原文档，已有目标或源文件哈希变化会拒绝写入。

## 核对变化

用 [inspect_blend.py](../scripts/inspect_blend.py) 对比清单。普通编辑用 `--compare`，只改材质时可加严格检查。允许项参数可重复，每个名称必须与文件内完全相同。编辑共享材质时将所有应受影响的对象列入范围，控制器和变形数据仍受保护。

```powershell
& $exe -b --factory-startup $rev --python-exit-code 1 -P "$scripts\inspect_blend.py" -- --compare 'work\before.json' --look-only --allow-object '目标对象' --allow-material '独立色板' --report 'work\after.json'
```

若同时刷新了打包预览，另列 `--allow-image '图像数据名'`。检查会比较网格及曲线坐标、拓扑和 UV、常用骨骼数据、材质指派、常用节点值与嵌套节点组、动作曲线、部分约束与修饰器、相机、灯光、场景和图像哈希。脚本不穷举所有自定义属性、节点参数、权重、几何节点结果、缓存或外部文件内容。对重要改动另做 [姿态检查](motion.md) 和 [同机位复渲](render.md)。严格检查失败时查看差异，修正越界编辑或回到正确文件。
