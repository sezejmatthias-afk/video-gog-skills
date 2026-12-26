---
name: smart-app-builder
description: "Smart App Builder，用于新建或改造桌面、Web 和本地优先应用，以及将已有软件做成免安装版、安装包或自动打包流程。适用于交互式开发，保留手动操作，配置模型、API 与密钥，接入内置智能体、多轮工具和外部 Agent，实现音视频编辑、采纳撤回、随手记、内置说明书、Mock 验收或发行隐私检查。日常使用软件、写文案和一次性脚本通常无需调用。"
---

# Smart App Builder

让个人用户能独立完成主要任务，也能从界面接手助手或外部 Agent 的成果。用户只问方案时给建议，授权实现时完成开发、验证和交付。

## 先确定范围

- **新建应用**从[新建路线](references/new-app.md)选一条真实使用路径。
- **改造已有软件**从[改造路线](references/retrofit.md)核对入口、旧行为和数据。
- **明确的单项改动**直接选下表对应行。涉及旧接口、数据或启动路径时补读改造路线。
- 每次只读当前步骤命中的指南。只改界面或模型时跳过发行分支，核验成品时再读发行检查。引用、模板与脚本按需使用，避免预读整个目录或自动加载其他 Skill。脚本在本 Skill 目录运行，目标工程与测试产物另放。

## 按任务选读

| 当前任务 | 指南 |
| --- | --- |
| 跨入口复用业务逻辑、数据和权限 | [共享逻辑](references/architecture.md) |
| 双击启动、窗口与后台服务归属 | [桌面端](references/desktop.md) |
| 给别人用、免安装版、安装版、运行环境、升级与卸载 | [桌面发行](references/desktop-release.md) |
| 一键构建、改动后自动打包、提交或 CI 触发 | [自动打包](references/build-automation.md) |
| 发包前排除个人资料与密钥、核对压缩包和安装结果 | [发行检查](references/release-checks.md) |
| 首页、功能可发现性、状态恢复 | [交互](references/interface.md) |
| Provider、协议、模型下拉与能力匹配 | [模型服务](references/providers.md) |
| 保存后查看、复制、替换、清除 API 密钥 | [凭据管理](references/credentials.md) |
| 有模型配置需求的首次引导、教程与排错 | [模型上手](references/model-setup.md) |
| MCP、API、CLI、能力清单与用户接手 | [外部调用](references/agent-tools.md) |
| 边聊边改、可选建议、用户确认 | [内置助手](references/ai-assistant.md) |
| 内置智能体、多轮工具、推理选项、暂停与恢复 | [多轮执行](references/agent-runtime.md) |
| 让软件内的助手独立完成业务，按实际结果调整、返工或交付 | [业务智能体](references/domain-agent.md) |
| 创作输入框选模型、润色、扩写、改写 | [文本助手](references/text-assist.md) |
| 只改指定范围，保护其他内容与衔接 | [局部修改](references/partial-edit.md) |
| 会话、摘要压缩、记忆隔离与 Token 预算 | [上下文](references/context.md) |
| 常驻随手记、软件改进建议、逐条讨论 | [随手记](references/quick-notes.md) |
| 反馈提炼、风格与长期偏好 | [个人偏好](references/preferences.md) |
| 导入、项目、资源、回收站与备份 | [资源管理](references/workspace.md) |
| 队列、取消、超时、重复计费与恢复 | [任务](references/tasks.md) |
| 候选、对比、采纳、回退 | [版本](references/versions.md) |
| 模板、预设、跨模型协作与成品复核 | [工作流](references/workflows.md) |
| 开发音视频工作台、逐镜选择本地渲染或 API、时间线局部编辑、分轨采纳与视听复核 | [媒体制作与复测](references/media-execution.md) |
| 权限、费用、文件与外发边界 | [安全与费用](references/security.md) |
| 离线说明书、截图、搜索与功能直达 | [使用说明](references/documentation.md) |
| Mock、真实点击、个人用户验收 | [测试](references/testing.md) |
| 发布、原入口版本核对、开发交接 | [交付](references/delivery.md) |

例如，只改帮助搜索，先读「使用说明」。只做本地裁剪，读「局部修改」，跳过模型相关指南。只改密钥查看，读「凭据管理」。让助手调用工具先读「多轮执行」。要求它独立完成一项业务，先读「业务智能体」，再按需要核对协议、上下文、局部修改或成品复测。

## 执行准则

1. 复用现有工程，把需求写成操作和成功条件。可逆细节自行决定，关键歧义或缺少授权时才问。小任务在对话里记录即可。
2. 主要功能要从常规界面找得到、做得完。按需接入助手和外部工具，共用校验、任务、结果与权限。缺少密钥时保留适用的本地操作。
3. 先用隔离数据和 Mock 跑通，在授权范围内使用真实服务。助手建议由用户取舍，应用校验并执行。保护原作和配置，单次选择不自动变成长期偏好。
4. 用户流程改变时同步更新程序内给个人看的说明。机器清单和开发记录分开维护。实测关键路径，修复后重测，说明启动方式、证据、未测项和重要默认值。
