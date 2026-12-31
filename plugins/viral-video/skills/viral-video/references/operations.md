# 4.0 生产与调度协议

所有子命令均通过唯一树根入口 `"$R" "$P"` 执行，工作目录始终为用户项目目录。`E` 为 `projects/$P/episode-001`，可在进入流程前导出 `VIRAL_EPISODE=002` 切换集数。项目级 `creative_plan.json`、`media_sources.json`、`lore.md` 与各集独立场景和产物分别保存。主选题原文放在 `initialPrompt.md`，分集可用 `premise.md`。剧本结构、美术三库设定、导演分镜 Schema 与逐镜审片量表按需查阅 `craft/` 下的纯工艺规范。系统会在 `compile`、`storyboard animatic`、`render`/`judge`/`review`/`recover`、`stitch`、`run delivery` 及关键阶段验收 `PASS` 后自动静默刷新 `viewer.html`（不弹窗、不阻塞主流程，可设 `VIRAL_AUTO_VIEWER=0` 关闭）；随时可执行 `viewer` 打开页面或 `viewer --no-open` 手动刷新。

## 阶段调度

运行 `check`、`models`（需实时向厂商 CLI 查询最新目录时加 `--live`）和 `scaffold episode --init`。先写 `creative_plan.json`，再运行 `workflow`，按主模式加载唯一工作流真源 `modes/<primary>/workflow.json`。`resume` 列出就绪阶段，同层可并行。需追加前置条件时在 `E/production_plan.json` 的 `dependencies` 中列出阶段的直接前置阶段数组，不允许循环。需要跳过配音等无关阶段时用书面决策记录原因。

完成每阶段后执行 `finish 阶段名 产物路径...`（或已备齐真实证据 JSON 时直接 `finish 阶段名 --assess 结果文件.json 产物路径...` 单轮一步过审，亦可用 `checkpoint 批次文件.json` 在单次命令中按序批量提交多个已就绪阶段；出现新预警时仍会停在 `PENDING` 待核查），登记真实文件，避免登记日志或后续将改写的文件。动态输入集合增删（如新增/删除场景）会使后继凭据自动失效，按 `resume` 重新核实；向 `creative_plan.json` 补充标题/钩子/情绪曲线等延展字段或向 `media_sources.json` 追加 `sourcing_decisions`/`assets` 不会反向失效已通过的 `research`/`facts`，仅修改 `subtitle_options` 也不会使上游视频镜头失效。模型路由严格遵守 **本次用户显式指定（CLI `--provider`/`--model` / 环境变量 `VIRAL_*_MODEL` / 经 `initialPrompt.md` 校验的 `user_overrides`）> 全局 `providers.json` 的 `defaults` > 项目 `E/production_plan.json` 兜底 > 内置默认**；`check` / `models` / `resume` 均会直接透出 `effective_routes` 与来源 `source`。当 `creative` / `script` / `storyboard` 生效路由为 `delegate == "external"` 时，必须先执行 `run 阶段名 request.json` 调用目标外部模型，`finish` 门禁会核查 `logs/model_calls.jsonl` 留痕，未调用直接自写将被 `REWORK` 拦截。`run compile`、`run animatic`、`run render`、`run stitch` 执行对应步骤，亦可直接用同名顶层子命令。独立素材试验或试跑显式使用 `preview <service>`。阶段调度记录与镜头状态分开，`resume` 不会自动花费。项目根目录的 `production.db` 统一管理预算、任务、阶段凭据和事件，`production_state.json`、`shots_state.json`、`shot_registry.json` 为账本投影快照，禁止手工改写。

真实素材先查 `media_sourcing.md`，记录 `sourcing_decisions`、来源和许可。`media ... --manifest` 可向同一文件追加 `assets` 记录。复制人物音色须有明确授权。

在 `E/production_plan.json` 写 `{"routes":{"S01-001":"real_video","S01-002":"video"}}`。真实直剪、照片动效、用户素材、图形动画、已合成视频分别为 `real_video`、`real_photo_motion`、`user_clip`、`motion_graphics`、`composite`，后三者先制成视频再经 `"$R" "$P" media` 注册。AI 路由用 `video`，默认用 `r2v` 参考已批准的分镜，显式类型写入 `kinds`。无显式路由时，有本地记录走 `local`，否则走 `video`。未取得真实素材时先声明本地路由，避免误付费。跨来源或分批重制时将前镜尾帧手动导入下一镜参考，拆开连续镜头组。

## 静态分镜与连续动作

`compile` 后对需要生成的 AI 镜头执行 `storyboard animatic` 生成清单（或加 `--generate --concurrency 3` 直接按清单并发调用图像/编辑服务批量生成每镜静态参考图，默认并发由 `VIRAL_IMAGE_CONCURRENCY` 控制，范围 1–8）。制作三库资产与多波次关键帧时亦可用 `run image-batch batch.json --concurrency 3`（或 `preview image-batch`），支持 `depends_on` 分波并发与 `@<id>` 引用上一波产出路径；单张制作继续用 `run image` / `run edit`，再运行 `storyboard animatic` 刷新清单。逐镜检查实际图片与分镜一致后执行 `storyboard animatic --confirm`。改稿先 `storyboard animatic --unconfirm`，再更新并复核。纯本地镜头无需生成 AI 静态分镜。`render --dry-run` 返回 `needs_animatic=true` 时先补审核，不预留费用。若连续镜头的上一镜不在本批 AI 任务中，将已审尾帧作为下一镜独立参考，在场景源中将该镜 `use_prev_last_frame_as_first` 设为 `false`，重新编译和审核。

## 镜头执行与恢复

1. 默认只做本地编译和检查。需要外部连续性审查时显式用 `compile --with-continuity`。`compile` 从 `scenes/` 编译并按产物指纹复核，输入未变时自动复用；合并场景稿写入 `compiled_script.md`，若 `script.md` 已存在则保留原定稿剧本不覆盖。可在 `creative_plan.json` 设置 `max_ai_seconds` 限制累计预留的 AI 镜头秒数（含返工，非真实账单）；随时运行 `"$R" "$P" cost` 查看基于 `logs/model_calls.jsonl` 真实用量的分模型/分阶段耗时与参考费用汇总。
2. 用 `status` 读取 `production_report.json`（含 `cost_summary` / `fees`）、模型日志与 `production_state.json` 恢复进度。用 `judge` 审核待定的 AI 镜头。已有成片显示 `UNTRACKED` 或 `STALE` 时，确认内容、引用、审核及版本均符合后执行 `adopt 镜头ID "核查依据"`，否则定向重制。
3. `media` 或 `motion` 的 `--register-shot` 只产生待审本地候选，每次使用新输出路径。检查首中尾帧、转场、音频、来源、裁切、水印和画质后执行 `review S01-001 1 8.5 "具体依据"`（镜头 ID、当前版本、实际分数、备注；7分以下退回，未验不得填分）。
4. `render --dry-run`（或 `estimate`）核对执行清单。实际提交须用相同筛选参数和 `render --plan-id ID`，重试须重新预估。默认由 Agent 审片，委托服务时预估和执行均加 `--with-review`。`render` 默认只提交 `NEW`；`--failed-only` 只重试已核查失败的镜头；`--shot ID --retry` 显式返工；`--rejected-only` 针对 `REJECT`。每镜每种输入最多两轮提交预算。`UNRESOLVED` 有远程编号时先执行 `recover 镜头ID` 取回原任务并用 `judge` 审核；未取得编号时，确认无在途任务再执行 `resolve-task ID "任务号与结果"`。超时不得直接重投。
5. 所有来源共用 `stitch` 和 `.shots.json`。旁白优先复用指定音轨，无缓存时停止，只有显式执行 `stitch --synthesize-missing` 才依照 `speech` 服务、音色、模型、语速和台词合成并缓存于 `speech-cache/`。可加 `--crossfade 0.2` 做音画叠化。推荐将配音映射与音乐混音拆分为 **`E/voice_plan.json`**（`voice` 阶段产出，`{"voices":{"S01-001":"/绝对路径/voice.wav"}}`）与 **`E/mix_plan.json`**（`sound` 阶段产出，修改 BGM/音效不会失效上游 `voice` 凭据），同时完全向后兼容传统 `E/audio_plan.json`（合并优先级 `audio_plan.json < voice_plan.json < mix_plan.json`）。`mix_plan.json` 原生支持动态 BGM 控制、连续总音轨替换、跨镜音量均衡与响度归一化：`{"bgm":"/绝对路径/music.wav","bgm_gain":1.0,"bgm_loop":false,"bgm_start_s":0.0,"bgm_end_s":33.9,"bgm_stop_fade_s":0.18,"replace_clip_audio":true,"clip_audio_keep_windows":[[33.7,36.3]],"level_clips":false,"mute_shots":[],"mute_windows":[],"mute_fade_s":0.6,"duck_on_speech":false,"duck_gain":0.45,"fade_in_s":0.06,"fade_out_s":0.0,"loudnorm":true,"effects":[]}`。采用连续母带时执行[音画同步协议](craft/audio_sync.md)，切片、预演和 stitch 共享同一时间轴。每镜执行 `sync-preview ID` 并提交 Agent 判断。替换原声时逐镜配音也受静音控制。
6. `stitch` 前再次运行 `status` 确认全部镜头为 `ACCEPT`。混剪默认输出 `final/viral-master.mp4`（纯 AI 无外挂音轨时为 `<P>-<EP>.mp4`）及同名 `.shots.json`，可用 `--out` 指定新路径。字幕修改只重做后期预览与导出，换音轨只重跑合成与后续。

## AI 审核与后期交付

`compile` 后若 `continuity.json` 为 `PENDING`，由宿主 Agent 完整阅读 `continuity_prompt.txt` 执行时空与动作连续性核查并在验收证据中记录。分镜或编译后可随时运行 `"$R" "$P" physics profile [--shot ID]` 查看六大物理世界不变量风险画像，并在 `animatic` 或 `review` 阶段运行 `"$R" "$P" physics probe [--shot ID]` 生成零 API 成本的 2× 局部放大静帧探针（`physics_reports/<ID>_animatic_probe.png`）与五相原生高清时间条带（`physics_reports/<ID>_video_probe.png`）和连续采样视频（`physics_reports/<ID>_samples.mp4`）；复盘新物理违例时运行 `"$R" "$P" physics record-case --family ... --id ... --symptom ... --root-cause ... --prevention ... [--trigger ...] [--global]` 沉淀至项目或全局 `physics_rules.json`（详见[物理世界与空间一致性](craft/physical_reality.md)）。`render` 后运行 `status`，核对技术结果后提交 `finish render` 并验收，检查 `clips/<ID>-verN.mp4`、首中尾帧、完整音画并对照 `craft/review_rubric.md` 六维标准评分。`RETRY_REVIEW` 若为生成成功待审，执行 `judge S01-001 1 8.5 "具体证据"`（低于 7 分或任一单维 ≤5 分退回重制）。`review` 只用于本地注册素材。`status` 全部 `ACCEPT` 后才进入 `stitch`。

每轮后期使用新交付目录，按 `production.md` 完成 `run timeline 母版`、`run subtitle 母版`、字幕预览（ASS 路径）与 `run delivery 母版`。覆盖项目所有要求后再执行 `finish delivery final.mp4 final_clean.mp4`。`gate check <stage>` 为统一质量引擎的只读视图，与 `resume` / `audit` 保持一致。

## 存储与工作区搬迁

用 `paths` 确认实际路径。在工作区固定绝对路径 `VIRAL_PROJECTS_DIR` 和项目名 `P`，多集用 `VIRAL_EPISODE=002` 等编号。每项目一个 `production.db`，各表按 `episode` 隔离，账本内部自动将项目路径编码为 `@project` 相对标记。默认工作区下的 `projects/` 目录存产物，严禁将项目根目录设在技能目录或用户配置目录内。用户配置目录统一通过 `VIRAL_CONFIG_DIR` 解析（回退顺序：`VIRAL_CONFIG_DIR` → `$XDG_CONFIG_HOME/viral-video` → `~/.config/viral-video/`），其中 `preferences.json` 的 `voices` 可按风格 ID、服务名设置默认 `voice`、`rate`、`model`。沙箱环境若无法直接读取 `~/.config/viral-video/providers.json`，可通过 `VIRAL_PROVIDERS_JSON` 环境变量内联传入 JSON 配置，或运行 `"$R" "$P" config sync-sandbox <工作区配置目录>` 以 `0600` 权限同步配置文件并导出 `VIRAL_CONFIG_DIR`（运行 `"$R" "$P" config show` 查看当前生效配置源）。

移动整个项目文件夹后，关闭写入进程，在新位置固定 `VIRAL_PROJECTS_DIR` 后执行 `"$R" "$P" relocate <旧项目绝对目录>`。该命令原子备份并重写项目所属 JSON 清单（含 `voice_plan.json` / `mix_plan.json` / `audio_plan.json`）内的路径引用；随后执行 `compile`、`status`、`resume` 复核。备份与恢复均以整项目目录为单位。

## 本地照片运镜

`motion "$PLAN" photo.png out.mp4 --duration 3 --motion zoom-in --fit contain --anchor 0.5 0.36 --register-shot S01-002 --episode-dir "$E"`。锚点是适配画幅后从左上角起算的横、纵比例，范围 0–1，默认居中。推拉保持锚点固定，横移仅使用纵向锚点。横移、推拉均采用缓入缓出。生成后检查首尾裁切，尤其是 contain 的边缘主体。

分层视差使用 `motion "$PLAN" clean.png out.mp4 --duration 3 --motion zoom-in --fit cover --foreground subject.png`。两张图应同尺寸同构图，前景 PNG 带透明通道，背景不能再含该主体。前景运动幅度略大。没有合格图层时使用普通单图，无自动抠图。静止镜头使用 `--motion static`。

## 模型决策

Agent 依据[模型选择与验证](models/selection.md)复核摄影、角色与音画要求。先用 models audit 核对编译后的需求，再检查 estimate.decisions。模型硬条件不足时返回 Agent，禁止静默换模或复投。按阶段记录 model_choice 证据。
