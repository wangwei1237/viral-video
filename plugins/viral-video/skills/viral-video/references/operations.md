# 3.0 生产协议

每阶段按 [质量验收](quality.md) 执行，finish 会发起验收。

所有子命令均加前缀 `"$R" "$P"`，工作目录始终为用户项目目录。E 为 projects/$P/episode-001，可在进入流程前导出 VIRAL_EPISODE=002 切换集数。项目级 creative_plan.json、media_sources.json、lore.md 与各集独立场景和产物分别保存。主选题原文放在 initialPrompt.md，分集可用 premise.md。角色档案、世界观、导演意图、连续性、分镜和审核按需查阅 studio/ 下的专业指南。系统会在 compile、storyboard animatic、render/judge/review/recover、stitch、run delivery 及关键阶段验收 PASS 后自动静默刷新 `viewer.html`（不弹窗、不阻塞主流程，可设 `VIRAL_AUTO_VIEWER=0` 关闭）；随时可执行 `viewer` 打开页面或 `viewer --no-open` 手动刷新。

## 调度

运行 check、providers 和 scaffold episode --init。先写 creative_plan.json，再运行 workflow，按主模式加载 modes/<primary>/workflow.json（与 config/workflows.json 保持同步）。resume 列出就绪阶段，同层可并行。需追加前置条件时在 E/production_plan.json 的 dependencies 中列出阶段的直接前置阶段数组，不允许循环。需要跳过配音等无关阶段时用书面决策记录原因。完成每阶段后执行 finish 阶段名 产物路径...（或已备齐真实证据 JSON 时直接 `finish 阶段名 --assess 结果文件.json 产物路径...` 单轮一步过审，出现新预警时仍会停在 PENDING 待核查），登记真实文件，避免登记日志或后续将改写的文件。动态输入集合增删（如新增/删除场景）会使后继凭据自动失效，按 resume 重新核实；仅修改 `subtitle_options` 字幕样式不会使上游视频镜头失效。创意类阶段由宿主 Agent 完成，run 阶段名 可查看委派。run compile、run animatic、run render、run stitch 执行对应步骤，亦可直接用下述命令。独立素材试验或试跑显式使用 `preview <service>`。阶段调度记录与镜头状态分开，resume 不会自动花费。旧项目先运行 migrate 备份元数据并导入 SQLite，然后 compile、status。项目内部路径在账本中按项目相对位置保存。项目根目录的 production.db 管理预算、任务、阶段和事件，production_state.json 为兼容导出。shots_state.json、shot_registry.json 分别记录模型候选和本地版本，禁止手工改写。

真实素材先查 media_sourcing.md，记录 sourcing_decisions、来源和许可。media_prep --manifest 可向同一文件写入 assets。复制人物音色须有授权。

在 E/production_plan.json 写 {"routes":{"S01-001":"real_video","S01-002":"video"}}。真实直剪、照片动效、用户素材、图形动画、已合成视频分别为 real_video、real_photo_motion、user_clip、motion_graphics、composite，后三者先制成视频再经 media_prep 注册。AI 路由用 video，默认用 r2v 参考已批准的分镜，显式类型写入 kinds。无显式路由时，有本地记录走 local，否则走 video。未取得真实素材时先声明本地路由，避免误付费。跨来源或分批重制时将前镜尾帧手动导入下一镜参考，拆开 内置引擎 连续组。

## 静态分镜与连续动作

compile 后对需要生成的 AI 镜头执行 storyboard animatic --shots-per-image 1 生成清单。按清单里的参考顺序、镜头 ID 和路径用 run image 请求文件.json 或 run edit 请求文件.json 制作关键帧，再运行同一 animatic 命令刷新清单。逐镜检查实际图片与新版分镜，按用户授权完成审核后执行 storyboard animatic --confirm。改稿先 storyboard animatic --unconfirm，再更新并复核。纯本地镜头无需生成 AI 图片。render --dry-run 返回 needs_animatic=true 时先补审核，不预留费用。若连续镜头的上一镜不在本批 AI 任务中，将已审尾帧作为下一镜独立参考，在场景源中将该镜 use_prev_last_frame_as_first 设为 false，重新编译和审核。

## 镜头与恢复
1. compile 从 scenes 编译并按产物复核。输入未变时复用。可在 creative_plan.json 设置 max_ai_seconds 限制累计预留的 AI 镜头秒数（含返工，非真实账单）。估价还需核实提供方价格。
2. 用 status 读取 production_report.json、模型日志与 production_state.json 恢复进度。用 judge 审核待定的 AI 镜头。旧项目先备份再编译。已有 内置引擎 成片显示 UNTRACKED 或 STALE 时，确认内容、引用、审核及版本均符合后执行 adopt 镜头ID "核查依据"，否则定向重制。
3. media_prep 或 kenburns 的 --register-shot 只产生候选，使用新输出路径。检查首中尾帧、转场、音频、来源、裁切、水印和画质后执行 review S01-001 1 8.5 "具体依据"。参数为镜头、当前版本、实际分数、备注。7分以下退回，未验不得填分。viewer --no-open 和 gate check render 均按当前路线和审核结果展示。
4. render --dry-run 核对清单。render 默认只提交 NEW，--failed-only 只重试已核查失败的镜头。--shot ID --retry 显式返工；--rejected-only 针对 REJECT。每镜每种输入最多两轮包装器提交。UNRESOLVED 有远程编号时先执行 recover 镜头ID 取回原任务并用 judge 审核。未取得编号时，确认无在途任务再执行 resolve-task ID "任务号与结果"。超时不得直接重投。上游内部重试或手动直调不计入该预算。
5. 所有来源共用 stitch 和 .shots.json。旁白优先复用指定音轨，缺失时依照 speech 服务、音色、模型、语速和台词缓存合成结果。可加 --crossfade 0.2 做音画叠化。定制音色、已有试配或混剪时仅生成一次旁白，E/audio_plan.json 示例 {"voices":{"S01-001":"/绝对路径/voice.wav"},"bgm":"/绝对路径/music.wav","bgm_gain":0.12,"effects":[{"file":"/绝对路径/hit.wav","time":1.2,"gain":0.6}]}。各非必需项可省。voices 替换原声，未指定的对白保留。旁白不可缺失或超长。先按风格包处理音色。多轨侧链、J/L cut 和特殊转场可用 FFmpeg 精剪，按终剪重建时间轴。
6. stitch 前再次 status。混剪默认输出 final/viral-master.mp4 及 .shots.json，用 --out 指定新路径。字幕修改只重做 production.md 的预览与导出，换音轨只重跑合成与后续。费用未知保持 null，交付附 production_report.json 与素材、审核、同步说明。

## AI 审核和交付

默认由宿主审核。compile 后若有 continuity_prompt.txt，由 Agent 执行其叙事检查并记录结果。render 后运行 status，检查 clips/<ID>-verN.mp4、首中尾帧、完整音画和 studio/clip-review/rubric.md，按需要增加特效审核。RETRY_REVIEW 若为生成成功待审，执行 judge S01-001 1 8.5 "具体证据"。此处 1 是最新版本。低于 7 分退回，已被自动审核否决的镜头应修改后重制。events 列出可用提供方任务 ID。任务未明先核实，禁止盲目重投。review 只用于本地素材。status 全部 ACCEPT 后才合成，混剪报告与成片作为最后核准依据。

默认无第三方音轨的纯 AI 项目使用内置连续片段合成、TTS 对齐及可选 --crossfade。混剪或复用音轨走本地合成，输出统一的镜头时间数据。每轮使用新交付目录，按 production.md 完成 run timeline 母版、run subtitle 母版、字幕预览、run delivery 母版。覆盖项目所有要求后再执行 finish delivery final.mp4 final_clean.mp4。viewer --no-open 可单独刷新。gate check <stage> 为统一质量引擎的只读视图，与 resume / audit 保持一致。

2.0.1 起，正式 render 前须按 resume 登记前置产物，render 会登记运行结果。--failed-only 只选经核查为 FAILED 的任务，--retry 需要指定镜头。修改镜头意图、时长、路线、必要能力后重新审核本地素材。连续镜头需要适配器支持 first_frame，无法支持时先拆分或调整分镜。

## 存储与迁移

用 paths 确认实际路径。在工作区固定绝对路径 VIRAL_PROJECTS_DIR 和项目名 P，多集用 VIRAL_EPISODE=002 等编号。每项目一个 production.db，各表按 episode 隔离。默认工作区下的 projects 目录存产物，禁止将项目根目录设在技能或配置目录。用户配置目录统一通过 VIRAL_CONFIG_DIR 解析（回退顺序：VIRAL_CONFIG_DIR → $XDG_CONFIG_HOME/viral-video → ~/.config/viral-video/），其中 preferences.json 的 voices 按风格 ID、服务名设置 voice、rate、model。上层设置明确指定的音色优先。

升级前关闭旧版工作进程，先备份整个项目。首次打开项目自动在事务内导入发现的旧分集库，保存只读来源的备份。逐集运行 migrate 复核并归档未修改的旧库，before-v2 下保留恢复副本。旧凭据缺少新版审查证据时重新审核，无须直接重做视频。不要并行运行两个版本。迁移失败保留原库，排查后再继续。

搬迁时关闭写入进程，复制整个项目。新位置固定项目根路径后执行 relocate 旧项目绝对目录。该命令备份和调整已知 JSON 清单里的项目内部路径，外部引用、任意文本和项目外的交付文件需另行核查。再次 compile、status、resume。备份恢复以整项目为单位，不要只复制运行中的数据库。
