# 本地工具与专项检查

工作台能完成的操作沿用当前项目。独立审片、交付要求高于工作台默认规格或需兼容旧工程时，再用下列脚本。先确认本次交付规格、授权的素材和输出目录。独立脚本的产物需要按镜号和版本导回工作台才会进入选片流程。

## 八类资产交接

| 对象 | 检查点 | 修改后复查 |
| --- | --- | --- |
| 剧本与镜头表 | 谁知道什么、开口者与反应者、固定镜号 | 相关台词、动作、伏笔和下一镜 |
| 人物与道具 | 定妆、年龄、服装、道具持有者、资料来源 | 受影响的参考图和已选画面 |
| 空景与站位 | 无人底图、带人母镜、出入口、距离、光向和轴线 | 动作连接、屏幕方向和接触点 |
| 声音 | 角色干声、同期、音乐动机、环境、效果，保留分轨 | 先听同场对话，再定时长、口型和字幕 |
| 关键帧与预演 | 首尾状态、接触帧、文字底图、时间版预演 | 原尺寸校字，检查构图和持续时间 |
| 请求与回执 | 输入版本、服务、授权类别、任务号、费用状态 | 未明状态先对账，保留已成功素材 |
| 试片与选片 | 源片、版本、入出点、尾态、相邻镜、意见依据 | 局部复查后看连续片段，核对正式选片 |
| 精剪与交付 | 母版、字幕、音轨、工程、复核证据和授权记录 | 重开成品，按本项目规格复测，检查包内内容 |

按需查阅[阶段复核](stage-gates.md)、[资产与声音](asset-processing-and-audio.md)和[后期归档](post-delivery.md)。同一修复连续两次无改善时，核查源素材、剪辑、声音和合成，优先选择能保留已有成果的办法。

## 本机 PowerShell

```powershell
# 从仓库根目录运行。先激活装有相应依赖的 Python 环境，并将 FFmpeg 加入 PATH。
$dramaScripts = (Resolve-Path -LiteralPath './skills/short-drama-pipeline/scripts').Path
$dramaPython = (Get-Command python -ErrorAction Stop).Source
$env:HF_HUB_OFFLINE = '1'
& $dramaPython -X utf8 "$dramaScripts/check_master.py" --help
```

已安装到其他目录时，把 `$dramaScripts` 指向当前技能下的 `scripts`。缺依赖时先用已有工具。`HF_HUB_OFFLINE` 只影响相关模型库。用户仅要求 Mock 或不使用模型时，跳过模型推理、下载、部署和外部请求。把 `$master` 设成待核对文件，`$checkDir` 设成当前版本的独立复核目录。以下示例适用于 60 秒、720×1280、30 fps 竖屏，时长容差取约一帧。`check_master.py` 默认按 16:9、至少 1920×1080、58–63 秒检查，其他规格要明确覆盖。最小值只能检出低于下限的文件，交付指定分辨率、总帧数或恒定帧率时另查实际值。

```powershell
[void][IO.Directory]::CreateDirectory($checkDir)
& $dramaPython -X utf8 "$dramaScripts/check_master.py" $master --min-width 720 --min-height 1280 --aspect 9:16 --min-fps 30 --min-seconds 59.96 --max-seconds 60.04 --json "$checkDir/01_check_master.json"
if ($LASTEXITCODE -ne 0) { throw '母版规格异常，查看报告' }
& $dramaPython -X utf8 "$dramaScripts/review_clip.py" $master --out $checkDir --grid12 --slice '30.50,4.50,复核01.mp4' --skip-1x --no-player
```

`--no-player` 只禁止自动打开播放器。另行播放带声音的片段，完整观看目标动作及其前后接缝。网格只能帮助定位，无法证明没有单帧闪切。

## 七个脚本的适用范围

| 脚本 | 用法与限制 |
| --- | --- |
| `audio_pipeline.py` | `split` 拆分连录，`inspect` 比较频谱和底噪，`ab-test` 做同场试听，`align-plan` 生成对白对齐节点。只改字幕时无需改声音 |
| `review_clip.py` | `--grid12` 十二帧审片格，`--slice` 按起秒、时长和文件名导出，`--zoom` 和 `--frames` 定位细节 |
| `check_master.py` | 检查母版尺寸、画幅、帧率、音轨和时长。记录命令、报告和未检查项 |
| `qc_gate.py` | `cuts` 找镜内跳切。`label`、`seams`、`blind-asr`、`speed-audit` 配合母版报告组成旧工程的五项检查。先看各子命令 `--help` |
| `upscale_2k_vfi.py` | 仅在已允许使用现有本机模型且确实需要精修时使用。核对 `--plan`、`--out-dir`、`--rife-dir`、`--span-weights` 和温控参数。先测关键细节、文字和硬切，再扩展 |
| `ark_video_task.py` | 明确选择方舟时才考虑 `submit`、`poll`、`image`、`audio`。读取当前服务的输入限制和价格，按镜号及版本核对原回执。旧工程中涉及的 arkcli 和云端处理工具需要另查本机可用性，不能据此自动安装或外发。不要把示例账号、价格或媒体入库范围沿用到下一项目 |
| `archive_delivery.py` | 兼容旧版交付目录与回执。核对 `--version`、`--dir`、`--account-suffix`。指定 `--excel` 会修改验收表，先核对授权与备份。归档后检查包中是否有密钥、签名链接或未授权素材 |

旧版 `seams --plan` 和 `speed-audit` 使用逐镜数组、帧单位的 `in`、`out` 及可选 `knots`。先校验帧率、边界、变速点和总帧数。不要将工作台导出的 `timeline.json` 直接当作旧计划。`label` 只适用于对应标识布局，`blind-asr` 依赖本地转写模型及匹配的字幕。缺条件写“未测”或“不适用”并列明原因。保留原始检查结果，不要用跳过检查的归档表示已通过。

## 已有工程的命令速查

以下每行单独选用。沿用前文的 Python 和脚本目录。变量取当前项目的授权文件路径与实测值。先核对输入文件、输出目录和退出状态，失败时查看该项报告。不要把示例阈值套用到含剪点的合成片。

```powershell
# 录音分句、频谱与同场试听
& $dramaPython -X utf8 "$dramaScripts/audio_pipeline.py" split $recording --out-dir $linesDir --prefix $speakerId
& $dramaPython -X utf8 "$dramaScripts/audio_pipeline.py" inspect $voice --ref $referenceVoice --json "$checkDir/voice.json"
& $dramaPython -X utf8 "$dramaScripts/audio_pipeline.py" ab-test --line1 $lineOne --reply $reply --line2 $lineTwo --bgm $music --out "$checkDir/dialogue.wav"
& $dramaPython -X utf8 "$dramaScripts/audio_pipeline.py" align-plan --video $clip --mix $dialogue --start $startSeconds --dur $durationSeconds --json "$checkDir/alignment.json"

# 预期一镜到底的源片，随后按交付要求选择母版检查
& $dramaPython -X utf8 "$dramaScripts/qc_gate.py" cuts $clip --max-cuts 0 --json "$checkDir/cuts.json"
& $dramaPython -X utf8 "$dramaScripts/qc_gate.py" label $master --min-height-ratio $heightRatio --json "$checkDir/02_label_qc.json"
& $dramaPython -X utf8 "$dramaScripts/qc_gate.py" seams $master --plan $framePlan --json "$checkDir/03_seams_qc.json"
& $dramaPython -X utf8 "$dramaScripts/qc_gate.py" speed-audit $framePlan --expected-frames $totalFrames --json "$checkDir/05_speed_audit.json"
```

只有已获准使用现有转写模型、字幕格式和样式匹配时，才选 `blind-asr $master --subtitles $subtitleFile --style $dialogueStyle --json "$checkDir/04_blind_asr_qc.json"`。可选超分与插帧脚本需另行指定已授权的依赖与权重路径。缺少权重时先交付可用原片与待处理清单，尊重项目对本地模型的限制。
