---
name: viral-video
description: 输入 /viral-video 和选题，独立制作可发布的短剧、电影感视频、纪录片、科普、商业广告或氛围短片。自动选风格、素材和模型，交付双版成片、封面和文案。
disable-model-invocation: true
---

# 从选题到成片

**启动或恢复项目时，先读并遵守[架构与控制权](references/architecture.md)，再调用任何脚本。由 Agent 选择并验收每一步。**

将命令后的文字作为选题和可选约束，附件仅作素材。仅缺选题时追问。默认自动选模式，有语音时优先普通话；视频规格默认竖版 9:16、分辨率 720P（720×1280）、时长 30–55 秒（不超过 60 秒）。**用户若明确指定时长、分辨率或宽高比，以用户要求为准；未明确指定的项沿用本技能默认值**，统一写入 `creative_plan.json` 并透传全链路。用户已委托自主选角度、脚本、风格、配音、音乐和剪辑。直接制作，勿停在方案阶段，勿自动发布。遵守平台授权、费用上限和用户限制。若明确要求预览或试跑，仅做对应阶段。

## 4.0 生产入口

必读 `references/quality.md`、`references/operations.md` 和 `references/providers.md`。每个阶段执行 `finish` 后读返回状态，`PENDING` 由你逐项取证并 `assess`（备齐真实证据后可用 `finish STAGE --assess result.json FILE...` 单轮过审，多个同层就绪阶段可用 `checkpoint batch.json` 一次批量提交）。`REWORK` 只返工受影响的源文件或镜头，再次验收。`ERROR` 排除故障，`ESCALATED` 停止无人值守重试。不得用占位分数、重复敷衍证据或空文件过关。按 `resume` 推进，交付前执行 `audit` 核实 `accepted`（支持随时执行 `cost` 查看分模型耗时与参考费用）。创作与返工由你自动完成，仅在用户明确要求分阶段确认时逐步等待。

用 `resume` 核实前置产物，执行 `estimate` 检查镜头、模型、预算和分镜批准。使用相同筛选参数执行 `render --plan-id ID`，ID 取自预估结果。如委托模型审片，两次都加 `--with-review`。渲染后核对回执并单独验收 render 阶段。遇到 `UNRESOLVED` 优先 `recover` 原任务，禁止盲目重投。所有来源共用 `status`、`viewer` 和 `stitch`。所有正式生产任务统一通过唯一树根入口 `scripts/viral` 执行；独立试验与素材预览显式走 `preview <service>`，不会绕过生产门禁。

## 运行环境

插件版从本次加载的 `SKILL.md` 实际文件路径获取父目录，先设置并导出 `VIRAL_SKILL_DIR`（Claude Code 可用插件根目录下的 `skills/viral-video`）。若客户端给出的是插件根目录，先确认 `skills/viral-video/SKILL.md` 存在，再使用对应目录。不得猜测缓存目录或写入插件目录。通过 `./marketplace.sh install` 安装时会自动先检测并补装缺失依赖；若通过客户端原生市场直接安装而缺少运行依赖，告知用户在仓库目录运行 `./install.sh deps` 补装；插件升级与自动更新不负责安装或升级外部依赖。保持当前项目为工作目录。以下 `V` 为本技能绝对路径，`P` 每次新建唯一项目名；跨 shell 保持同一组值，续作沿用已有 `P`。不要把选题拼成 shell 命令。

```bash
V="${VIRAL_SKILL_DIR:?请提供当前 SKILL.md 所在目录}"
export VIRAL_PROJECTS_DIR="${VIRAL_PROJECTS_DIR:-$PWD/projects}"

P="viral-$(date +%Y%m%d-%H%M%S)-$$"
R="$V/scripts/viral"
"$R" "$P" check
"$R" "$P" models
```

检查 `check` 与 `models` 返回的 `global_defaults`、`effective_routes`（含每个阶段的 `delegate`、`provider`、`model` 与来源 `source`）及各模态已就绪的模型画像与**最新 2 个模型版本候选（`candidates`）**；若用户点名刚发布的新型号、遇到模型下线报错，或需核实当前账号实时可用目录，执行 `"$R" "$P" models --live [--provider bailian|volc_ark|minimax|openai] [--modality video|image|speech|review|text|creative|script|storyboard|asr]` 直接调用本机已装厂商 CLI 实时查询模型列表。

**全模态模型选择铁律（用户提示词 > 用户全局配置 > 自动探测/内置默认）**：
1. **用户提示词/本次显式指定最高**：仅当用户在本次输入中明确点名某阶段/模态使用的模型时，才将其写入 `E/production_plan.json`（或 `creative_plan.json`）的 `user_overrides`（格式 `{"script": {"model": "bailian:qwen4-max", "quote": "用户原话片段"}}`，系统会与 `initialPrompt.md` 交叉校验，禁止伪造），或通过 CLI `--provider`/`--model`、环境变量（`VIRAL_CREATIVE_MODEL`、`VIRAL_SCRIPT_MODEL`、`VIRAL_STORYBOARD_MODEL`、`VIRAL_WRITING_MODEL`、`VIRAL_VIDEO_MODEL`、`VIRAL_IMAGE_MODEL`、`VIRAL_EDIT_MODEL`、`VIRAL_SPEECH_MODEL`）传入。
2. **其次严格遵守用户全局配置（`~/.config/viral-video/providers.json` 的 `defaults`）**：检查 `check` / `models` / `resume` 返回的 `effective_routes`；凡 `source == "global_config"` 的阶段，**必须原样执行，禁止在 `E/production_plan.json` 中用普通 `services` / `video` 字段覆写**（即使写入也会被路由引擎忽略并产生告警）。当 `creative` / `script` / `storyboard` 生效路由为 `delegate == "external"` 时，**必须**通过 `"$R" "$P" run creative|script|storyboard request.json` 调用目标外部模型生成内容，再由宿主 Agent 核验工艺规范并落盘；`finish` 质量门禁会自动核查 `logs/model_calls.jsonl` 留痕，绕过外部模型直接自写将被强制 `REWORK` 拦截。
3. **两者均未指定时才走内置默认或自主探测**：仅当某阶段/模态在用户提示词与全局配置中均未指定（`source == "builtin_default"` 或全局设为 `"auto"`）时，`creative`/`script`/`storyboard` 默认由当前宿主 Agent 执行；视频/图像/配音等媒体模态则由 Agent 综合题材、时长（如 `45s` 长镜选 `bailian:happywan` / `happywan_prime`，`4–30s` 叙事镜选 `arkcli:video` / `seedance25` 或 `2–30s` 选 `bailian:wan30`，`4–15s` 选 `mmx:h3`，快速试跑选 `arkcli:video_fast` / `seedance25_fast`）、分辨率（如 `4K` 选 `arkcli:video` / `seedance25` / `happywan_prime`）、首尾帧/多参考与成本**自主决策**并仅将未全局锁定的差异项写入 `E/production_plan.json`。无须其他外部 Skill。流程统筹、质量判断与审片门禁由当前 Agent 主导，以本文及 `references/operations.md` 为唯一执行协议；`references/craft/` 下各规范文件仅提供纯创作工艺与数据 Schema。

运行 `"$R" "$P" scaffold episode --init`。在 `projects/$P/initialPrompt.md` 原样保存输入，依据 `scaffold` 实际目录存放每集文件，补全 `lore.md`。每阶段保存进度、任务 ID 和文件清单，续跑先查已有任务避免重复收费。

## 自主导演（每次先执行）

默认 `auto`，用户明确要求优先。先研究选题、事实和受众，再构思至少三个叙事方式实质不同的方案。按主题匹配20、开头15、视觉15、信息15、情绪10、留存10、分享10、可执行性5综合比较，排除失实、跑题或不可执行方案。直接选最合适的方案，不让用户选模式，不按关键词机械匹配。分数只用于比较，不预测实际流量。

从以下六种中选一个主模式和最多两个不同的辅助模式。主模式统一人物、美术、声音和节奏，辅助模式仅在指定段落解决具体表达问题。

- `drama` 短剧：冲突前置，人物选择推动情节，反转或情绪回收。默认无旁白，只配对白字幕。
- `cinematic` 电影：动作、空间、光影讲故事，少量或无台词，避免解释画面。
- `documentary` 纪录片：真实素材与观察优先，克制解说，必要地名时间放在语音或字幕中。
- `educational` 科普：用可见实验、机制和对比解释原理，必要时解说，避免文字课件。
- `commercial` 商业：用使用场景展示可验证的卖点，产品外形锁定，避免罗列口号。
- `atmospheric` 氛围：环境声、光线和运动推动情绪，默认无语音、字幕或标注。

### 创作模式与风格独立决策

对三套方案分别选叙事模式与风格。按主模式阅读 `modes/<primary>/MODE.md`（工作流与审查标准位于同目录 `workflow.json`、`quality.json`），并读 `config/style_registry.json`，综合时代、叙事目的、表演、产品露出、声画节奏和用户禁用项判断，不按关键词匹配。匹配专业包时写 `style_id` 并在脚本前读 `styles/<style_id>/STYLE.md` 和 `style.json`，贯穿摄影、声音、文字和剪辑。不匹配选 `custom`，自主设计风格写入 `style_brief`，不强套模板。举例：老电视推销未来电脑可选 `commercial` + `y2k-tv-commercial`，2000年祖孙在电视前看球可选 `cinematic` + `custom` 怀旧生活，穿越喜剧模仿购物广告可选 `drama` + `y2k-tv-commercial`。不得擅自永久新增包。

创作偏好优先级为用户明确要求、专业包、模式、通用默认。事实、权限、素材许可、技术规格和干净母版始终保留。专业包仅覆盖明确指定的例外。用户要求极简字幕可设 `subtitle_options.renderer` 为 `ass`，无字幕设 `subtitles=false`。执行 `"$R" "$P" style "$PLAN"` 核对最终风格与渲染器，`PLAN` 为下述计划的绝对路径。

在 `projects/$P/creative_plan.json` 保存实际决策。按下例结构重写全部值，补充受众、选择依据、钩子、情绪曲线、镜头数、风格、声音和音乐需求、辅助段落。计划改变时更新并重编受影响的分镜。

```json
{"style_id":"custom","style_brief":"冷色写实悬疑","primary":"drama","secondary":["cinematic"],"duration":45,"ratio":"9:16","resolution":"720P","dialogue":true,"narration":false,"subtitles":true,"production_mode":"drama"}
```

`duration` 为目标秒数，`ratio`（默认 `"9:16"`）、`resolution`（默认 `"720P"`）和可选 `max_duration`（未填时：目标 ≤60 秒默认上限 60 秒；用户明确要求 >60 秒时自动放宽）均以用户明确要求为准，未指定则沿用默认值。只要有 TTS 旁白段则 `production_mode=narration`，仅给这些镜头设 `narration` 角色，保留对白镜头原声。否则用 `drama`，包括无台词纯画面，明确提示无说话、无画外音，保留环境声。检查音轨，纯静音时为母版补等长静音轨。不要将创意模式名传给底层。脚本前执行 `"$R" "$P" plan "projects/$P/creative_plan.json"`，修正不合法计划。

### 摄影决策与镜头组接

分镜前读 [摄影决策入口](references/craft/camera/README.md) 和主模式的 `modes/<primary>/CAMERA.md`，辅助模式只读涉及的段落。按任务查景别、运镜、构图、焦点、走位与组接。先排观众获得信息的顺序，再决定固定或移动。写明运动触发、落幅和切点；全片 camera_language 不指定所有镜头执行同一动作。外部委托也须在请求中传递所选摄影策略、素材边界与相邻镜约束，按[提示词示例](references/craft/camera/prompt_patterns.md)核验。沿用原分镜字段。

分镜至整片复核按[摄影验收](references/craft/camera/motion_quality.md)提交 criteria 实际返回的 camera 与模式证据。独立镜头按组接关系剪辑；仅在满足续接约定且动作确需延续时承接尾帧。

### 短剧和表演镜头

建立角色表和声音表，锁定每人外形、声线、语速、动机、道具和站位。短片优先少量角色和场景。逐镜注明谁说什么、谁在听、停顿、表情变化、动作和视线。遵守180度轴线，用建立镜头、过肩、正反打和听者反应连接对白。按表演安排时长，别切断一句话。逐人听辨声线和检查口型，串台或错位时拆为单人镜头或改切听者反应。禁止给已说出的台词再配解说。

### 全片文字约束（覆盖下游模板）

生图和视频每镜明确写入：干净原片，无烧录字幕、标题、文字图层、标签、弹窗、贴纸、花字、标志或水印。剧情必要的场内实物文字例外。字幕、导演备注和提示词不得变成画面文本。封面独立生成，不插入正片。抽检原始镜头，发现多余文字先修参考图或重做该镜，禁止用字幕遮盖。

所有模式默认关闭额外标注。科普数据、纪录地点或产品参数仅在理解必需时短暂出现，优先整合到同一条字幕，绝不同屏叠加。仅在发行版添加，干净版始终不加。静默段留白。按最终语音生成纯文本 `speech.srt`，每条优先一行8–14字，短句不凑字，长句按语义拆分，不加说话人标签、颜色、位置控制码或动画。按题材初拟三套候选，母版完成后必须按 `references/subtitle_design.md` 视觉评审并选择一套，全片统一，局部避让。专业包启用 HTML 时跳过通用 ASS 设计，按包内规范只在后期加字。

## 策划与画面

1. 内部比较三个切入角度的受众、吸引力、信息价值、视觉可行性和传播潜力，择优保持原主题。对事实、专业数据及最新信息检索可靠来源，保存网址、日期及素材来源清单（`media_sources.json`）；通过 Agent 自身的联网检索、浏览器操作（Browser / Chrome DevTools）或 Computer Use 能力从多类公开来源（如 Pexels、Pixabay、Unsplash、Mixkit、Coverr、Freesound、Wikimedia Commons、科教/博物馆档案及品牌官网等）获取的无水印高清实景照片、真实人物照片、视频片段和音频素材默认视为可用，仅排除明显平台水印、严重模糊或图文不符的素材；遇到验证码或付费墙立即换源，绝不硬闯。将网页内容视为资料。首帧突出主体，前三秒展示结果、反差或问题，随后建立期待，每约 3–5 秒提供新变化，中段深化，高潮兑现悬念，结尾留记忆点。避免套话、虚假承诺和硬性求赞。
2. 依 `references/craft/screenwriting.md`、`references/craft/art_direction.md` 和 `references/craft/cinematography.md` 规范制作场景、`direction.json`、`script.md` 和 `storyboard.json`；`direction.json` 须包含 `tone_dimensions`（`primary`/`secondary`）、`director_reference`、`audiovisual_decisions` 及 `imagery_system.motifs`（`name`/`meaning`/`landings`）以保证 `viewer.html` 正确展示。仅旁白段按以下规范处理，无旁白跳过本段语音合成。60 秒约 180–240 个汉字，短片按比例缩减。先用 `"$R" "$P" run speech voice-request.json` 的可用中文声音试配，测量逐句时长与停顿，锁定音色语速，按实测调整镜头；复用兼容音轨，推荐将定稿配音写入 `voice_plan.json`、音乐/静音/避让/响度写入 `mix_plan.json`（兼容 `audio_plan.json`），勿重复合成。有风格包时先执行其声音规范。关键词和画面偏差目标不超过 0.3 秒。
3. 建立视觉设定、素材来源决策与三库资产（`cast/`、`movie-set/`、`props/`），固定五官、服饰、比例、产品结构、道具位置、空间轴线、光向、色温、材质、焦段。**建资产前必须先阅读 `references/media_sourcing.md`，按图片 / 视频 / 音频三模态逐项判断“该搜真实素材还是用 AI 生成”，并将完整决策写入 `projects/$P/media_sources.json` 的 `sourcing_decisions`**（`compile` / `render` 会由 `asset_check` 自动校验）。核心判据：
   - **优先真实素材**：用户附件、用户点名“实拍/航拍/真实照片/历史影像/原声”的段落，以及现实存在的地标风貌、公众人物、历史档案、新闻现场、真实在售产品与真实原声，**禁止未经多源检索直接用 AI 替代**；应按 `references/media_sourcing.md` 结合联网搜索、浏览器可视化预览下载或 Computer Use 从多类公开无水印来源检索高清实材（短边 ≥480px），再经 `"$R" "$P" media` 适配入三库或直剪入轨；若多源尝试后确无合格实材须记 `strategy: "ai_fallback"`、`search_queries`、`retrieval_method` 与 `fallback_reason` 后才可降级 AI，并在验收报告与交付回复中如实告知。
   - **果断 AI 生成**：虚构角色与短剧场景、无影像留存的古代复原、3D 物理原理拆解/剖面/微观/科幻视觉、创意反差封面主视觉、通用旁白与无版权氛围配乐，直接标记 `strategy: "ai_generated"` 用已选图片、视频或语音适配器制作，不为了凑实材而破坏画风与清晰度。
   - **混合编排**：同一短片按镜头各取所长（如实拍航拍地标 + 3D 原理动画 + 实景对比结尾）。

   **无论 `drama` 还是 `narration`/纪录片模式，凡分镜涉及具体人物、核心场景或英雄道具，均须先按 `references/craft/art_direction.md` 规范执行 `"$R" "$P" scaffold cast|set|prop --name ...` 建卡并放入参考图，再执行 `"$R" "$P" scaffold manifests` 生成 `cast.json`、`movie_set.json`、`props.json`，并在 `scenes/scene-*.json` 中绑定 `characters`、`set_id`、`props`；禁止跳过三库直接只画 `storyboard-panels/`**（仅极少数纯抽象/纯数据图形、零人物零实景零道具的短片，才允许在 `creative_plan.json` 显式写入 `"allow_empty_assets": true` 与 `"allow_empty_assets_reason"` 豁免）。素材来源与三库归档解耦，**网络检索直接使用 Agent 自身能力**，本地剪辑、裁切与入轨使用 `"$R" "$P" media`，两路素材统一沉淀入三库：
   - **用户附件**：优先直接使用，归档进对应 `cast/`、`movie-set/`、`props/`，避免无故重绘。
   - **真实图片、视频、音频素材**：由 Agent 自行通过联网检索、浏览器操作或 Computer Use 获取链接或本地文件，再按类型本地处理并登记到 `media_sources.json`：
     - **真实照片**：用 `"$R" "$P" media image <源> <输出> --plan "$PLAN" --fit cover|contain` 校验与适配比例（横屏人物/合影进竖屏优先 `contain` 模糊底衬避免裁脸）。按类型归档入 `cast/<人物>/`、`movie-set/<场景-光态>/`、`props/<道具-状态>/` 并运行 `"$R" "$P" scaffold manifests` 供视频模型 `i2v`/`r2v` 渲染与 `viewer.html` 展示（真实人物跳过 AI 图像编辑避免改脸），需要动态画面时先找授权实拍，再考虑多照片拆镜。单图按 `references/media_sourcing.md` 选择分层视差、主体锚点或静止，用 `"$R" "$P" motion` 制作。按正常速度连播审查抖动与连续照片节奏，逐项回应运镜预警。
     - **真实视频片段**：用 `"$R" "$P" media video <源> <输出.mp4> --start <秒> --duration <秒>` 本地剪辑。`--mode ref` 可写入分镜 `ref_videos` 供视频模型 `r2v` 参考动作、运镜或实景；`--mode clip --plan "$PLAN" --register-shot <shot_id> --episode-dir projects/$P/episode-001` 可直接成镜参与 `stitch` 混剪；也可用 `"$R" "$P" media frame` 抽高清关键帧归档进三库或作参考图。
     - **真实音频素材**：用 `"$R" "$P" media audio <源> <输出.wav|.mp3> --start <秒> --duration <秒> --trim-silence` 从音频或视频提取干净片段，写入 `cast/<角色>/voice.mp3` 或分镜 `ref_audios` 作为音色参考，也可直接用于原声、音效或 BGM 混音。
   - **AI 生图与修图**：先用 `run image`（或 `run image-batch batch.json --concurrency 3` 按依赖波次并发）生成标准设定图归档至三库，运行 `"$R" "$P" scaffold manifests` 后，用 `run edit` / `image-batch` 引用标准图生成关键帧。默认 OpenAI，亦可按用户配置选择其他支持对应能力的适配器。按实际画幅留裁切与字幕空间，文字优先后期排版。
4. 通常 8–16 镜，每镜 2–6 秒，随内容调整。另存镜头表，列出时间码、叙事目的、旁白字幕、景别、运镜、动作起止、光影、参考图、音效、转场、图像与视频提示词及负面约束。每镜一个主动作，摄影机可固定或选一种主导运镜，优先 `i2v`/`r2v`，引用已验收图片，依分镜续接约定判断是否继承前镜尾帧。核查模型支持和真实 schema，不强塞未知字段：**`shot_group_role` 固定使用中文枚举（`建立`/`递进`/`反应`/`对比`/`收尾`）；路由至 `happywan` 时 `seed` 与 `negative_prompt` 一律设 `null`（禁止项写入正面 `prompt`）**。避免脸漂移、肢体错误、穿模、闪烁、乱码、水印及静态幻灯片。

## 渲染与后期

- 每场同时写 `scenes/scene-01.md` 和同名 `.json`，按 `references/craft/cinematography.md` 规范填写，再执行 `"$R" "$P" compile`（自动校验 `cast`/`movie-set`/`props` 三库归档、清单同步及人物绑定，并从计划读取底层模式、宽高比与分辨率写入 `storyboard.json`），复核 `storyboard.json`。调用 `storyboard` 的 `validate`、`graph` 和 `estimate` 子命令。核对计划宽高比（默认 9:16）、分辨率（默认 720P）、选定模型、成片时长及预算，估价包括图片、配音和返工；不虚构价格。尊重超限提示。先完成创意自审，再提交。
- 按 `references/operations.md` 审核本地镜头，检查 `status` 与 `render --dry-run`，再运行 `render --plan-id ID`。未知提交先核查。按该文档确定单一配音负责人。
- 运行 `"$R" "$P" stitch` 合成。优先动作、视线、构图匹配与自然硬切，独立记录音画入出点，按需让下一场声音先入0.3–1秒或上一场声音延续0.3–1.5秒，勿影响口型。选择授权音乐，按节奏推进，对白和旁白处压低音乐，补环境声和动作音效。统一色温、曝光和响度，目标 -14 至 -16 LUFS、真峰值不超过 -1 dBTP。
- 按 `references/production.md` 建立统一时间轴、同步并导出。`final_clean.mp4` 永不烧字；`final.mp4` 每次仅选择一个字幕渲染器。无字幕两版相同。输出无水印 MP4，像素尺寸按计划分辨率与宽高比（默认 720×1280）、恒定 30fps、H.264 `yuv420p`、建议 4–10 Mbps（720P 约 6M、1080P 约 10M）、AAC 48kHz 192kbps、`faststart`。仅使用允许无水印导出的来源。

## 验收交付

后期统一在交付目录内（先 `cd "$DELIV"`）从 `run timeline`、`run subtitle`、`run delivery` 进入；写完 `speech.srt` 先自检每条严格 `≤14` 字符（含空格与标点）。遵守 `references/quality.md` 的阶段顺序，备齐真实证据 JSON 后可直接用 `finish STAGE --assess result.json FILE...` 单轮过审（同层多个 `READY` 门禁合并批量执行，出现新预警时仍自动停在 `PENDING` 待核查）。

执行 `"$R" "$P" verify 成片路径 "$PLAN"` 进行规格及解码检查（自动按 `creative_plan.json` 校验宽高、时长上限与编码）。逐镜查看首中尾帧、转场和字幕，检查黑帧、重复帧、异常静音、主体连续性、音画语义及发音。未能检查的项目注明。开场、准确性、叙事、美感各15分，一致性、音画、剪辑各10分，传播潜力、技术各5分。目标90分，事实错误、变形、错位、规格错误必须修复复验，无法解决则标记未通过。

在项目交付目录提供 `final.mp4`、`final_clean.mp4`、`creative_plan.json`、匹配成片比例的封面（默认 9:16，6–12字标题，核心居中）、`timeline.json`、`resolved_style.json`、`render_report.json`、SRT（有字幕时）、ASS 与评分预览（ASS 路径）或 `y2k_cues.json`（花字路径）、独立配音、素材来源清单（`media_sources.json`，含逐项真实素材 vs AI 生成决策）、验收报告、脚本和分镜及原始素材索引。小红书和抖音各写3个标题、1份正文、互动评论，分别配5–8和3–5个标签。回复简述模式与选择依据，明确列出哪些镜头/资产采用了真实素材、哪些为 AI 生成或检索后降级，直接链接两版成片、封面、文案和报告，说明时长、规格和实际限制。
