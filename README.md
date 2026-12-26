# Video Gog Skills

从一段故事拆出分镜，决定哪一镜先做三维预演，再把选片、字幕、音轨和复核结果交接给后期。这里有四个可单独使用的 Agent Skill，包含中文工作流、参考资料、脚本和测试模板。

[短剧工作台](skills/short-drama-pipeline/SKILL.md) · [镜头设计](skills/video-production/SKILL.md) · [Blender](skills/blender/SKILL.md) · [应用开发](skills/smart-app-builder/SKILL.md)

## 选一个入口

| Skill | 适合的任务 | 可以先试的指令 |
| --- | --- | --- |
| [short-drama-pipeline](skills/short-drama-pipeline/) | 在 Video Gog 6.1 里逐镜判断、制作样片、复核与采纳 | 保留已有选片，逐镜说明是否需要 Blender。先预览方案，媒体接口用 Mock。 |
| [video-production](skills/video-production/) | 设计镜头、动作接点、静帧和视频提示词 | 把“车站递信”拆成四镜，注明信封在哪只手里，分别写静帧与动态提示词。 |
| [blender](skills/blender/) | 可编辑的三维场景、资产变体、机位、动作与渲染 | 先搭双人递信的构图，检查接触前、中、后三个姿态，再保存可编辑工程。 |
| [smart-app-builder](skills/smart-app-builder/) | 开发工作台、配置模型和工具、管理上下文、测试与发行 | 给现有应用补一套逐镜授权和预算检查，用本地模拟服务验证失败与恢复。 |

## 安装

下载仓库 ZIP 并解压，或使用 Git 克隆。只需把 `skills/` 下选中的技能目录复制到客户端的技能目录，保留 `SKILL.md`、`references/` 和 `scripts/` 的相对位置。一起安装四项可以保留跨技能引用。已有同名技能时先比较本地改动。

以下 PowerShell 示例适用于使用 `$CODEX_HOME/skills` 的环境，跳过已存在的目录。

```powershell
git clone https://github.com/sezejmatthias-afk/video-gog-skills.git
Set-Location -LiteralPath './video-gog-skills'
$codexRoot = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$skillsDir = Join-Path $codexRoot 'skills'
New-Item -ItemType Directory -Path $skillsDir -Force | Out-Null
foreach ($name in 'short-drama-pipeline','video-production','blender','smart-app-builder') {
    $destination = Join-Path $skillsDir $name
    if (Test-Path -LiteralPath $destination) {
        Write-Warning "已跳过 $name"
        continue
    }
    Copy-Item -LiteralPath (Join-Path './skills' $name) -Destination $destination -Recurse
}
```

重新加载客户端的技能列表或开启新会话。可以先用这一条指令检验技能能否被找到。

> $video-production 为“雨夜车站，两人交接一封信”设计四个分镜。只写镜头表，标注人物站位、视线、左右手、动作起止和是否值得三维预演。暂不生成素材。

## 四镜示例

| 镜号 | 画面 | 制作建议 | 复核重点 |
| --- | --- | --- | --- |
| S01 | 雨中的站台空镜 | 有底图先复用，缺片可直接生成 | 地点、光向、人物入画方向 |
| S02 | 两人交接信封 | 先做 Blender 预演 | 接触瞬间、持有人、信封方向 |
| S03 | 母亲犹豫的近景 | 直接生成或沿用现有选片 | 视线与上镜位置 |
| S04 | 女儿转身走向出口 | 先看走位和跟拍机位 | 遮挡、越轴和出画时机 |

在 Video Gog 中进入「导演 Agent → 本机模拟 → 制作样片 → 制作授权」。Mock 可以配合真实的 Blender 渲染。若视频端只接收图片，把中间姿态保留作本地复核，按服务能力提交允许的首尾图。在线生成的动作需要另行复看。详见[工具与授权](skills/short-drama-pipeline/references/director-agent.md)、[三维预演](skills/short-drama-pipeline/references/shot-setup.md)和[连续性台账](skills/short-drama-pipeline/references/continuity-ledger-template.md)。

## 运行条件

- 文字拆镜与脚本设计可直接使用。工作台操作需要另有 Video Gog 6.1。仓库只发布 Skill，不含工作台安装程序、私人项目、参考原图、密钥或大模型权重。
- 三维任务使用已安装的 Blender。可用独立后台进程，操作未保存的现场需要可用的 Blender MCP。参见[版本与路径](skills/blender/references/local.md)和[八种程序材质](skills/blender/references/studio.md)。
- 媒体工具按需使用 Python、FFmpeg、FFprobe、NumPy、OpenCV、Pillow、SciPy 与 SoundFile。运行前阅读[脚本说明](skills/short-drama-pipeline/references/local-tools.md)并核对依赖。只使用 Mock 时跳过需要模型的可选脚本。
- 真实接口可能产生费用。执行前核对服务、授权范围、素材附件和预算。避免将密钥、服务回执或含用户信息的工程提交到 Git。

## 本地自测

在仓库根目录执行以下两项，可检查应用模板、模拟服务、智能体工具执行和发行包检查器。

```powershell
python -B -X utf8 skills/smart-app-builder/scripts/selfcheck.py
python -B -X utf8 skills/smart-app-builder/scripts/selfcheck_release.py
```
