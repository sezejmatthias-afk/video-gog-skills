# 渲染、复验和分屏

变量见 [本机执行](local.md)。检查帧、视图层、相机、色彩管理、合成节点及外部输出路径。试片与原版使用同样的机位、曝光和采样。试片用独立文件名，终稿去掉试片缩放并核对实际像素。

成套资产的同尺总览、特写、透明单图及独立工程可使用[系列建模与交付](series.md)中的批处理。重复出图先分清新工程与已有打包预览的版本更新。

## 单张 PNG

[render_still.py](../scripts/render_still.py) 在独立进程中渲染指定场景到新的 PNG，不回写工程。默认用当前帧和场景，可加 `--scene`、`--frame`、`--percent` 和 Cycles 的 `--samples`。默认探测本机 GPU，支持 `--device keep` 保持设备设置或 `--device cpu`。显存、驱动失败时查日志，必要时换新路径重试 CPU。活动的合成文件输出节点需要先处理额外写入位置。

```powershell
& $exe -b --factory-startup $rev --python-exit-code 1 -P "$scripts\render_still.py" -- --out 'work\proof.png' --percent 25 --samples 8
& $exe -b --factory-startup $rev --python-exit-code 1 -P "$scripts\render_still.py" -- --scene '透明合成' --out 'work\alpha.png' --alpha --expect 2048 2048 --min-margin 80
```

以上尺寸与留白仅为示例。`--alpha` 开启透明胶片及 RGBA，检查 PNG 色彩类型、可见像素、全透明区域和四边留白。实际背景物体仍需按场景控制。`--expect` 校验实际宽高，`--min-margin` 按每侧像素检查透明留白。失败时仍可能有诊断图片，以退出码和验收结果为准。查看原图，尤其注意透明细丝、反射、边缘杂色、阴影和意外裁切。

## 工程与预览

- 新建并排展示副本时，先让 3D 视图对准主体。用 [review_layout.py](../scripts/review_layout.py) 创建成图与模型分屏。已有预览时按图像名替换，避免重复拆分窗口。
- 续改有打包快照的工程，用 [revise.py](../scripts/revise.py) 的配对参数逐一刷新受影响的预览。旧图必须是本地已打包的普通文件图像，不能有其他材质或内容使用者。若尺寸有意变化加 `--allow-resize`。不应改动纹理图。每组 `--scene-output` 使用项目真实场景名和磁盘目标路径，避免按 F12 后输出到旧版本。目标工程需是未占用的新路径。

```powershell
& $exe -b --factory-startup $rev --python-exit-code 1 -P "$scripts\review_layout.py" -- --image 'work\main.png' --out 'work\review.blend'
& $exe -b --factory-startup $rev --python-exit-code 1 -P "$scripts\revise.py" -- --preview '旧展示图名称' 'work\main.png' --preview '旧透明图名称' 'work\alpha.png' --scene-output '展示' 'work\main.png' --scene-output '透明合成' 'work\alpha.png' --out 'work\updated.blend'
```

两条命令是不同用途，按需选择。最终文件应使用正式渲染和最终交付路径。打包外部贴图，核查库、UDIM、序列、字体和模拟缓存。重新打开交付文件，用 [检查脚本](../scripts/inspect_blend.py) 核对材质输出、未打包路径、相机、动画和图像哈希。未打包不等于丢失。缺少相机也可能是仅交付模型的有意设置。必要时独立复渲或回读导出格式。

用户要求直接看 Blender 时，按[窗口与内存](viewing.md)检查已有窗口、选择总工程或单件、核实实际显示的模型和快照。
