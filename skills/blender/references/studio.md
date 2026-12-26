# 材质库与摄影

## 复用材质

[materials.py](../scripts/materials.py) 提供八种可编辑的程序材质。设置 `BLENDER_SKILL_DIR` 后在 Blender 内按下方示例生成需要的材质。先在测试物体上检查比例、光照与表面反射，保留目标工程已有材质和单位。

```python
import runpy
from pathlib import Path
import os
scripts = Path(os.environ["BLENDER_SKILL_DIR"]) / "scripts"
lib = runpy.run_path(str(scripts / "materials.py"))
material = lib["make"]("jade", name="青玉试色", palette=("054039","23A88C","D6F3D8"), scale=1.0)
```

| 调用名 | 用途与调整重点 |
|---|---|
| `steel` | 拉丝钢。调整纹理长轴和切线方向，观察长条反射是否连续。 |
| `bronze` | 陈铜。按接触位置区分磨亮和沉积，减少均匀随机锈斑。 |
| `jade` | 青玉。玉絮和次表面散射随模型尺度调节。 |
| `glass` | 浅青玻璃。用有厚度、法线正确的表面，按厚度调整体积吸收。 |
| `fabric` | 靛蓝织物。检查经纬线方向和摩尔纹，衣物变形可改用 UV。 |
| `wood` | 胡桃木。对齐年轮轴和木材走向，检查端面与长面。 |
| `skin` | 暖调皮肤基底。结合角色肤色、散射距离、分区贴图和毛孔单独调整。 |
| `lacquer` | 朱红大漆。分别调整底色、清漆层和磨损。 |

函数每次创建独立材质。可选 `palette` 是三个 sRGB 六位十六进制颜色，默认沿用预设。纹理取物体局部坐标，`scale` 越大纹理越密。用样球作起点，根据资产真实比例、坐标空间和镜头试渲调整。已有精调材质优先做局部修改。

## 机位与光线

[studio.py](../scripts/studio.py) 只创建新对象。建模后先更新场景，传入要拍摄的主体，排除地面、参考板与灯具。白底、透明、产品或角色全身镜头可使用包围盒取景。环境长镜头或刻意裁切的特写，应按景别和视线手动构图。

```python
import bpy, runpy
studio = runpy.run_path(str(scripts / "studio.py"))
c = bpy.context
c.view_layer.update()
points = studio["bounds"](subjects, c.evaluated_depsgraph_get())
cam = studio["frame_camera"](c.scene, points, eye=(0,-1,.22), lens=65, margin=.08, ortho=False, activate=True)
lights = studio["lights"](c.scene, center, span, style="product", eye=(0,-1,.22))
```

先设置输出长宽比。上例沿用前一段的 `scripts`，`subjects` 是可见主体，`center` 是布光中心世界坐标，`span` 是受光范围的宽度。相机 `eye` 从主体指向观察者，`up` 默认局部画面上方参照世界 Z。默认不切换活动相机。正交用 `ortho=True`。有动作的主体可合并多个关键帧的世界包围角点后取景。几何节点实例、粒子、体积和运动模糊还需检查实际渲染边缘。

- `product` 适合道具。冷暖分离，保留环境反射和接触阴影。
- `reflective` 用窄长面光塑造金属和玻璃。通过反射条位置读曲率，必要时增加暗面以拉开轮廓。
- `soft` 适合柔和肖像和有机体。检查肤色、眼神光、毛发分离和暗面细节。
- 室内依据窗、门与实景灯源安排照明，控制透视和垂直线。外景先定时段、天空方向与前中后景层次。微距控制景深，确保关键结构清楚。不要把棚拍预设直接叠加到已有布光上。
