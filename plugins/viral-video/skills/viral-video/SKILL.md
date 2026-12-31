---
name: viral-video
description: 输入 /viral-video 和选题，独立制作可发布的短剧、电影感视频、纪录片、科普、商业广告或氛围短片。自动选风格、素材和模型，交付双版成片、封面和文案。
disable-model-invocation: true
---

# 从选题到成片

**由 Agent 自主规划、显式委托脚本执行、核查实物并验收每一步；脚本只负责单步校验与执行，不接管流程。**

## 1. 入口分流与全局红线

将命令后的文字作为选题与可选约束，附件仅作素材；仅缺选题时追问。

### 入口分流
- **新建正式成片**：按下方阶段 0 → 5 推进；用户已委托自主选模式、脚本、风格、配音、音乐与剪辑，直接制作，勿停在方案阶段。
- **续跑已有项目**：沿用已有项目名 `P`，先读 `resume` 与 `status`，有 `UNRESOLVED` 远程任务先 `recover` 原任务，禁止盲目重投。
- **独立试跑 / 预览**：用户明确要求仅预览或试跑某能力时，显式使用 `preview <service>`，只做对应阶段，不绕过正式生产门禁。

### 默认规格与不可违背的红线
- **默认规格**：竖版 `9:16`、分辨率 `720P`（`720×1280`）、时长 `30–55` 秒（上限 `60` 秒），有语音时优先普通话。**用户明确指定的时长、分辨率或宽高比优先于默认值**，统一写入 `creative_plan.json` 透传全链路。
- **权限与安全**：遵守平台授权、费用上限和用户限制；绝不自动发布，绝不硬闯验证码或付费墙，绝不把选题拼成 shell 命令。
- **干净原片与双版母版**：生图与视频每镜写明「干净原片，无烧录字幕、标题、文字图层、标签、弹窗、贴纸、花字、标志或水印」（剧情必需的场内实物文字例外）；封面独立生成不进正片；抽检到多余文字须修图或重做，禁止用字幕遮盖。`final_clean.mp4` 永不烧字，`final.mp4` 每次仅选一种字幕渲染器，无字幕时两版相同。
- **实材优先不造假**：真实地标、人物、档案、新闻与在售产品须先多源检索无水印实材，确无合格素材并记录 `ai_fallback` 依据后方可降级 AI；不得假称实拍。
- **门禁与证据真实**：正式任务统一走唯一树根入口 `scripts/viral`；每阶段按 `resume` 推进、`finish`/`assess`（或同层就绪批量 `checkpoint`）落盘，不得用占位分数、重复敷衍证据或空文件过关；遇到 `ESCALATED` 停止无人值守重试。创作与返工自动完成，仅用户明确要求分段确认时等待。

## 2. 参考文档按需读取表

不必开局一次性通读全部文档，按当前阶段按需读取单一事实源：

| 阶段 / 场景 | 必读参考文档 |
|---|---|
| 核对控制权边界、异常恢复或门禁细则 | [架构与控制权](references/architecture.md)、[生产与调度协议](references/operations.md)、[质量门禁协议](references/quality.md) |
| 模型选型、换模或外部写作模型 | [模型架构与自主选型](references/providers.md) |
| 选定主/辅模式与风格包 | `modes/<primary>/MODE.md`、`modes/<primary>/CAMERA.md`、`config/style_registry.json`、`styles/<style_id>/STYLE.md` |
| 实材 vs AI 决策与本地媒体处理 | [真实素材与 AI 决策指南](references/media_sourcing.md) |
| 剧本、美术三库、分镜与摄影 | [剧本规范](references/craft/screenwriting.md)、[美术三库](references/craft/art_direction.md)、[分镜 Schema](references/craft/cinematography.md)、[物理世界与空间一致性](references/craft/physical_reality.md)、[摄影决策入口](references/craft/camera/README.md) |
| 逐镜审片与摄影验收 | [六维审片量表](references/craft/review_rubric.md)、[物理世界与空间一致性](references/craft/physical_reality.md)、[摄影验收](references/craft/camera/motion_quality.md) |
| 时间轴、字幕设计与双版导出 | [时间轴与导出协议](references/production.md)、[字幕视觉设计](references/subtitle_design.md) |

## 3. 阶段 0：运行环境与模型路由

从本次加载的 `SKILL.md` 路径确定父目录并导出 `VIRAL_SKILL_DIR`（若宿主给出插件根目录，确认 `skills/viral-video/SKILL.md` 后使用该目录）；不得猜测缓存目录或写入插件目录。通过 `./marketplace.sh install` 安装会自动检测补装依赖；若原生市场直装缺依赖，提示用户在仓库目录执行 `./install.sh deps`（插件自动更新不改系统依赖）。保持当前项目目录为工作目录，跨 shell 保持同一 `V` 与 `P`：

```bash
V="${VIRAL_SKILL_DIR:?请提供当前 SKILL.md 所在目录}"
export VIRAL_PROJECTS_DIR="${VIRAL_PROJECTS_DIR:-$PWD/projects}"

P="viral-$(date +%Y%m%d-%H%M%S)-$$"
R="$V/scripts/viral"
"$R" "$P" check
"$R" "$P" models
```

- **Agent 选模**：先读[逐镜选模](references/models/selection.md)和[能力定义](references/models/capabilities.md)，按需查[型号与来源](references/models/catalog.md)及[摄影与音画](references/models/audio_visual.md)。区分接口硬约束、艺术偏好与待验证效果。模型变更、能力降级、样片费用和重投均由 Agent 按授权决定。
- **实时查模**：读取 `check`/`models` 返回的 `global_defaults`、`effective_routes` 与 `candidates`；遇新型号或需核实账号实时目录时执行 `"$R" "$P" models --live [--provider ...] [--modality ...]`。
- **全模态模型路由铁律**（完整优先级、环境变量表与 型号详见[模型选型指南](references/providers.md)）：
  1. **用户本次明确指定最高**：通过 `--provider`/`--model`、对应环境变量，或经 `initialPrompt.md` 原话交叉校验的 `user_overrides`（禁止伪造 quote）生效。
  2. **严格遵守全局默认配置**：`effective_routes` 中 `source == "global_config"` 的阶段禁止用 `E/production_plan.json` 普通 `services`/`video` 覆写；当 `creative`/`script`/`storyboard` 为 `delegate == "external"` 时，必须执行 `"$R" "$P" run <stage> request.json` 留痕于 `logs/model_calls.jsonl` 后再核验落盘，绕过将被门禁 `REWORK` 拦截。
  3. **均未指定时自主决策**：创意/剧本/分镜默认由当前宿主 Agent 完成；视频/图像/配音按题材、时长、分辨率、首尾帧/多参考与成本自主选型，仅把未全局锁定的差异项写入 `E/production_plan.json`。无须依赖其他外部 Skill。
- **初始化工作区**：执行 `"$R" "$P" scaffold episode --init`，在 `projects/$P/initialPrompt.md` 原样保存用户输入，并补全 `lore.md`。

## 4. 阶段 1：自主导演与创意计划（`creative` / `research` / `facts`）

1. **选题调研与三方案比较**：核查事实、数据与受众并记录来源至 `projects/$P/media_sources.json`（网页内容仅作资料）。构思至少 3 套叙事方式实质不同的方案，按「主题匹配 20 / 开头 15 / 视觉 15 / 信息 15 / 情绪 10 / 留存 10 / 分享 10 / 可执行性 5」比较（仅用于方案择优，不预测流量），排除失实、跑题或不可执行方案，直接选最优项，不让用户选模式、不按关键词机械匹配。
2. **模式选择**（1 个主模式 + 最多 2 个辅助模式；辅助模式仅作用于指定段落）：
   - `drama` 短剧：冲突前置，人物选择推动反转或情绪回收；默认无旁白，仅对白字幕。
   - `cinematic` 电影：动作、空间、光影叙事，少量或无台词，避免解释画面。
   - `documentary` 纪录片：真实素材与观察优先，克制解说，必要地名时间进语音或字幕。
   - `educational` 科普：用可见实验、机制与对比解释原理，必要时解说，避免文字课件。
   - `commercial` 商业：用使用场景展示可验证卖点，锁定产品外形，避免罗列口号。
   - `atmospheric` 氛围：环境声、光线与运动推动情绪；默认无语音、字幕或标注。
3. **风格与模式独立决策**：读 `modes/<primary>/MODE.md` 与 `config/style_registry.json`。匹配专业包时写 `style_id` 并读 `styles/<style_id>/STYLE.md` 与 `style.json`；不匹配选 `custom` 并写 `style_brief`，不强套模板、不擅自新增包。优先级：用户明确要求 > 专业包 > 模式 > 通用默认（事实、许可、技术规格与干净母版不可被覆盖）。
4. **定稿并校验 `creative_plan.json`**：重写全部字段，补充受众、选择依据、钩子、情绪曲线、镜头数、声音音乐需求与辅助段落。有 TTS 旁白则 `production_mode="narration"`（仅旁白镜设 `narration` 角色，对白镜留原声）；否则用 `"drama"`（含纯画面无台词，纯静音母版须补等长静音轨）。脚本前依次运行 `"$R" "$P" plan "$PLAN"` 与 `"$R" "$P" style "$PLAN"` 核对合法性与最终渲染器：

```json
{"style_id":"custom","style_brief":"冷色写实悬疑","primary":"drama","secondary":["cinematic"],"duration":45,"ratio":"9:16","resolution":"720P","dialogue":true,"narration":false,"subtitles":true,"production_mode":"drama"}
```

## 5. 阶段 2：剧本、三库资产与声音准备（`script` / `cast` / `set` / `props` / `voice` / `sound`）

- **剧本与导演阐述**：按[剧本规范](references/craft/screenwriting.md)与[分镜 Schema](references/craft/cinematography.md)编写 `script.md` 与 `direction.json`（含 `viewer.html` 所需的 `tone_dimensions`、`director_reference`、`audiovisual_decisions`、`imagery_system.motifs`）。叙事结构确保首帧突出主体、前三秒抛出结果/反差/问题、每 3–5 秒提供新变化、高潮兑现悬念、结尾留记忆点，避免套话与硬性求赞。
- **声音规划**：先读主模式的 `AUDIO.md`、[声音一致性](references/craft/voice_consistency.md)和[音画同步](references/craft/audio_sync.md)。Agent 试配并试听对白或旁白，按实测调整节奏。演唱、配音对口型、乐器与强节拍镜头先定正式母带、角色档案和转场，按完整镜头清单切片，再将 `audio_sync` 与 `sync` 写回场景源稿。

- **素材决策与三库强制归档**：建资产前必读[真实素材与 AI 决策指南](references/media_sourcing.md)，按图片/视频/音频三模态将完整 `sourcing_decisions` 写入 `media_sources.json`（用户附件优先；真实世界可验证对象优先通过 Agent 联网检索、浏览器或 Computer Use 获取多源无水印高清实材；虚构角色、古代复原、3D 原理动画与通用旁白/配乐果断 AI 生成；同一短片可混编）。
  - 凡涉及具体人物、核心场景或英雄道具，无论何种模式均须按[美术三库规范](references/craft/art_direction.md)执行 `"$R" "$P" scaffold cast|set|prop --name ...` 归档参考图，并运行 `"$R" "$P" scaffold manifests` 生成 `cast.json`/`movie_set.json`/`props.json`，禁止跳过三库只画分镜图（仅纯抽象/纯数据、零人物场景道具短片可在 `creative_plan.json` 写 `"allow_empty_assets": true` 与 `"allow_empty_assets_reason"` 豁免）。
  - 本地素材适配/剪辑/提取走 `"$R" "$P" media` 与 `"$R" "$P" motion`（完整参数见[素材指南](references/media_sourcing.md)与[操作手册](references/operations.md)）；AI 设定图与关键帧走 `run image` / `run edit` 或按依赖分波并发的 `run image-batch batch.json --concurrency 3`。

## 6. 阶段 3：分镜、摄影、编译与预演（`storyboard` / `compile` / `animatic`）

- **摄影与镜头设计**：分镜前读[摄影决策入口](references/craft/camera/README.md)与 `modes/<primary>/CAMERA.md`（辅助模式仅读对应段落）。先排信息出现顺序，再决定固定或运镜；每镜写明动作起止、运动触发、落幅、切点与 `narrative_purpose`，`camera_language` 不得强制全片做同一运动；外部委托须传递摄影策略、素材边界与相邻镜约束，按[提示词示例](references/craft/camera/prompt_patterns.md)核验。
- **分场源稿与字段约束**：通常 8–16 镜（每镜 2–6 秒），每场同写 `scenes/scene-NN.md` 与 `scene-NN.json`，每镜一个主动作、一种主导运镜，优先 `i2v`/`r2v` 并绑定三库清单；仅在同空间光态确需动作续接时设 `use_prev_last_frame_as_first: true`。严格遵守[分镜 Schema](references/craft/cinematography.md) 枚举与模型护栏（如 `shot_group_role` 用中文枚举、`happywan` 场景/镜头 `seed` 与 `negative_prompt` 置 `null`）。
- **编译与静态预演**：
  1. 执行 `"$R" "$P" compile`（本地编译 + 三库与实材校验 + 生成 `continuity_prompt.txt`；如需外部连续性服务显式加 `--with-continuity`），复核 `storyboard.json` 与连续性。
  2. 运行 `storyboard validate`、`storyboard graph`，检查无误后验收 `compile`。
  3. 对 AI 镜头执行 `storyboard animatic`（可加 `--generate --concurrency 3` 并发出图），按[物理世界与空间一致性](references/craft/physical_reality.md)运行 `physics profile` / `physics probe` 生成 1:1 2× 局部放大探针图，逐镜核查静帧构图、安全区与六大物理不变量（非对称器物三维朝向、有效功能面接触、重力支撑与流体、刚体几何与手部解剖、光影反射矢量场、唯一器物守恒），发现反向或错位须局部编辑或重绘修正后再执行 `storyboard animatic --confirm` 并验收 `animatic`。

## 7. 阶段 4：镜头生产、审片与恢复（`render` / `review`）

1. **先预估再提交**：编译后执行 `models audit`，重点镜头执行 `models match --shot ID`，检查缺项与参考素材限制。运行 `"$R" "$P" estimate`（或 `render --dry-run`）核对镜头清单、路由模型、估算时长/费用与 `plan_id`（需考虑图片、配音与返工，不虚构价格，尊重超限提示）。确认后用**相同筛选参数**执行 `"$R" "$P" render --plan-id ID`；如委托外部审片模型，两次均加 `--with-review`。重投或换模前必须重新预估。
2. **独立验收 `render` 与逐镜 `review`**：渲染完成后用 `status` 核对技术回执并单独执行 `finish render` 验收；随后逐镜查看实际视频（首中尾帧、完整音画与连播；激活物理不变量的镜头运行 `physics probe` 查看五相原生高清时间条带及 `<ID>_samples.mp4`，按计划帧率（≥3 FPS）核验三维朝向、功能面接触、重力流体、刚体与解剖守恒、光影反射及单实例永存，违反任一不变量按对应否决轴 `≤ 5` 一票否决；新发现的物理故障原型用 `physics record-case` 沉淀入规则库），对照[六维审片量表](references/craft/review_rubric.md)和[摄影验收](references/craft/camera/motion_quality.md)执行 `judge`（AI 镜头）或 `review`（本地注册镜头）。待全部镜头均为 `ACCEPT` 后，单独提交并验收 `review` 阶段。
   - 有驱动切片的候选逐镜执行 `sync-preview ID`，Agent 对照正式音轨检查口型、节拍、身份、口音和跨镜衔接，写入专项评估后再验收 review。混剪必须沿用切片计划的转场和母带偏移。
3. **异常与恢复**：遇到 `UNRESOLVED` 优先 `recover <shot_id>` 拉回原远程任务，未确认失败前严禁重投；详细状态机与定向返工命令见[操作手册](references/operations.md)。随时可用 `"$R" "$P" cost` 查看分模型耗时与参考费用，用 `viewer` 浏览离线审片页。

## 8. 阶段 5：混剪、后期字幕与验收交付（`editing` / `timeline` / `subtitle` / `quality` / `delivery`）

1. **混剪成母版（`editing`）**：确认 `status` 全镜 `ACCEPT` 后执行 `"$R" "$P" stitch`（缺失旁白默认停止，仅显式 `stitch --synthesize-missing` 补合成）。注重动作、视线与构图匹配，自然硬切，按需做 0.3–1s 声音先入或 0.3–1.5s 延音（不影响口型）；对白/旁白处压低配乐并补环境声与音效，统一色温、曝光与响度（目标 `-14` 至 `-16 LUFS`、真峰值 `≤ -1 dBTP`）。
2. **时间轴、字幕与双版导出（`timeline` / `subtitle` / `delivery`）**：每轮后期新建交付目录（如 `DELIV=projects/$P/episode-001/delivery-v1`）并先 `cd "$DELIV"`，按[时间轴与导出协议](references/production.md)依次执行：
   - 按最终语音写纯文本 `speech.srt`：每条优先一行 8–14 字且**严格 `≤14` 字符（含空格与标点）**，不加说话人标签或控制码；默认关闭额外标注，理解必需时整合进同条字幕不叠加，静默段留白。
   - `run timeline "$MASTER"` 校时 → `run subtitle "$MASTER"` 同步；ASS 路径须按[字幕视觉设计](references/subtitle_design.md)完成三套候选视觉评审（HTML 风格包或无字幕跳过 ASS）。
   - `run delivery "$MASTER"` 导出双版无水印 MP4（按计划分辨率与宽高比、恒定 `30fps`、H.264 `yuv420p`、720P 约 `6M` / 1080P 约 `10M`、AAC `48kHz 192kbps`、`faststart`），核查返回的 `render_report`（含是否降级）。
3. **成片技术校验与 100 分自审（`quality` / `audit`）**：
   - 执行 `"$R" "$P" verify final.mp4 "$PLAN"` 与 `verify final_clean.mp4 "$PLAN"` 核对规格与解码；逐镜检查黑帧、重复帧、异常静音、主体连续性、音画语义、口型与发音（未检项如实注明）。
   - 整片 100 分自审（目标 `≥90` 分）：开场 15 / 准确性 15 / 叙事 15 / 美感 15 / 一致性 10 / 音画 10 / 剪辑 10 / 传播潜力 5 / 技术 5。存在事实错误、严重变形、错位或规格错误必须返工复验，无法解决则标记未通过。
   - 完成 `finish delivery` 后执行 `"$R" "$P" audit`，仅当 `accepted == true` 且全部交付物复核完毕后报告通过。
4. **交付清单与回复规范**：
   - **交付目录文件**：`final.mp4`、`final_clean.mp4`、`creative_plan.json`、匹配成片比例的独立封面（默认 `9:16`，6–12 字标题，核心居中）、`timeline.json`、`resolved_style.json`、`render_report.json`、SRT（有字幕时）、ASS 与评分预览（ASS 路径）或 `y2k_cues.json`（花字路径）、独立配音、`media_sources.json`（含逐项实材 vs AI 决策）、验收报告、脚本、分镜与原始素材索引。
   - **社媒配套文案**：小红书和抖音各给 3 个标题、1 份正文、互动评论，分别配 5–8 和 3–5 个标签。
   - **最终回复**：简述模式与选择依据，逐项列出真实素材 / AI 生成 / 检索后降级明细，直接链接双版成片、封面、文案和报告，并说明时长、规格与实际限制。
