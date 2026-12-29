# 真实素材与 AI 生成决策指南

制作三库资产（`cast/`、`movie-set/`、`props/`）、关键帧及音视频轨道前，**先逐项判断“该找真实素材还是用 AI 生成”**，并将决策写入 `projects/$P/media_sources.json` 的 `sourcing_decisions`（由 `asset-check` 在 `compile` 和 `render` 阶段自动校验）。禁止为了省事或追求“统一画风”而未经检索直接用 AI 伪造可实拍的真实地标、人物、新闻或原声；也禁止为了凑实材而硬塞低质水印图或破坏虚构/原理动画的视觉连贯性。

---

## 一、总判定原则（按优先级）

1. **用户明确指令优先**：用户指定“实拍 / 航拍 / 真实照片 / 历史影像 / 原声 / 实录”的段落，必须先检索真实素材；用户指定“动画 / 3D 拆解 / 风格化 / 二次元 / 脑洞短剧”的段落，直接用 AI 生成。
2. **用户附件优先**：用户上传的图片、视频、音频直接归档入三库或轨道，不无故重绘。
3. **真实世界可验证对象 → 优先真实素材**：现实中真实存在且观众会用真实记忆对照的对象（地标建筑、地理风貌、公众人物、历史照片/影像、新闻现场、真实在售产品、真实实验或自然奇观），优先检索无水印、清晰度达标的真实素材。
4. **不可实拍或虚构创意对象 → 直接 AI 生成**：虚构角色与短剧场景、无影像留存的古代场景复原、3D 原理拆解/剖面/流体/微观/宇宙可视化、未来/科幻/超现实视觉、风格化海报封面主视觉，直接走已选图片/视频适配器制作。
5. **混合策略优于“全真”或“全 AI”**：同一部短片可按镜头/资产混编——例如科普片用**真实航拍地标（实材） + 3D 物理原理模型动画（AI） + 真实结尾对照实景（实材）**，兼顾真实可信度与视觉解释力。

---

### 真实对象需要连续画面时

1. 优先遵守用户指定和附件要求。否则先找与叙事相符、有权使用的实拍片段。检查时间、地点和人物，不能把无关活动画面充当新闻现场。
2. 缺少合格视频时，优先选多张互补照片，拆成独立镜头，按“环境 → 主体 → 细节”切换景别。将检索结果、选择理由和素材来源写入对应的 sourcing_decisions。不要把同一张图重复推近。
3. 只有单张照片时，先判断是否有已对齐的透明前景和去除主体后的干净背景。有则可用 motion --foreground 做轻微视差，无则选择主体锚点推拉、横移或有意静止。不得捏造人物动作、表情或事件。
4. 一般让单张照片停留 2–4 秒，长旁白可穿插实拍细节。单图超过 4 秒、照片连续超过 6 秒或相邻同运镜需在审片时说明必要性。用户要求和有意的档案停留可以保留。

## 二、分模态（图片 / 视频 / 音频）判定矩阵

| 模态 | 优先检索真实素材（`real_*`） | 混合方案（`real_photo_to_video` / `real_ref_to_ai`） | 直接 AI 生成（`ai_generated`） |
|---|---|---|---|
| **图片（Photo / 参考底图）** | 真实地标与自然风景、历史老照片与档案、真实公众人物肖像、新闻现场、真实品牌产品实物、生活/宠物/城市实拍。用 `"$R" "$P" media image` 适配比例入三库（真实人物**禁用** AI 修图改脸）。 | 以无水印实拍照片入 `movie-set/` 或 `props/`，驱动已选视频适配器 `i2v`/`r2v` 生成运镜与动态光影；或用 `"$R" "$P" motion` 直接生成平滑推拉摇移镜头（人脸保真或防审核拒答首选）。 | 虚构人物三视图、短剧虚构场景、古代历史复原、3D 原理沙盘/剖面图、微观/科幻/抽象概念、强构图反差封面主视觉（统一经 `"$R" "$P" run image\|edit`）。 |
| **视频（Video 片段）** | 真实航拍地标、现代生活/宠物/自然 B-roll、真实新闻/采访/发布会、体育/科学实验实录、公开无水印纪录片素材。用 `"$R" "$P" media video --mode clip --register-shot` 直剪入轨。 | 找不到可直接成镜的高清竖版实拍视频时，用实拍横版视频通过 `--mode ref` 写入 `ref_videos` 给视频模型 `r2v` 参考运镜和物理运动；或抽高清关键帧 `"$R" "$P" media frame` 入三库再驱动生成。 | 找不到无水印实拍视频且无法用实拍照片动效覆盖的镜头、以及全部虚构剧情表演、3D 物理机理动画、跨时空创意转场。 |
| **音频（Audio 声轨）** | 真实人物原声/演讲/采访金句、标志性历史录音、真实动物/自然/城市现场环境声与拟音、明确授权/CC0 音乐。用 `"$R" "$P" media audio` 提取修剪，写入 `cast/<角色>/voice.mp3`、`ref_audios` 或直接混音。 | 用真实原声短片作音色参考驱动角色表演镜头，保持口型与真实声线接近。 | 通用科普/纪录片普通话旁白（`"$R" "$P" run speech`）、虚构短剧原生对白、无版权风险的授权氛围配乐与通用拟音。 |

---

## 三、多源素材库与分层检索手段（禁止只搜单一站点）

不要把检索局限于 Wikimedia Commons；**根据题材与模态主动组合多类公开无水印来源，并按需升级使用宿主 Agent 的浏览器操作或 Computer Use 能力**：

### 1. 推荐多源素材矩阵（按需组合，不限以下示例）

| 题材 / 模态 | 推荐优先来源 | 适用场景 |
|---|---|---|
| **高清实拍图片** | Unsplash、Pexels、Pixabay、Openverse、Wikimedia Commons | 城市、日常、宠物、自然、科技、商业氛围、人物与静物 |
| **高清实拍视频（含竖屏 B-roll）** | Pexels Videos、Pixabay Videos、Mixkit、Coverr、Internet Archive、Wikimedia Commons | 航拍、自然奇观、城市空镜、生活日常、宠物动作、实验实录 |
| **真实音效 / 环境声 / 免版税音乐** | Freesound（CC0/CC-BY）、Pixabay Sound Effects / Music、Mixkit Audio、Wikimedia Commons Audio | 动物叫声、雨声/街道/室内环境声、动作拟音、无版权 BGM |
| **历史档案 / 科学 / 太空 / 博物** | NASA Image & Video Library、NOAA、ESA、Library of Congress、大都会/史密森尼/故宫等博物馆开放档案 | 纪录片、科普实验、历史影像、天文地理 |
| **中文地标 / 现实品牌 / 实时新闻产品** | 品牌官网新闻室（Press Kit）、景区/高校/科研机构官网、权威媒体公开原图与实测图 | 国内地标、真实在售产品、最新科技发布会与事件 |

### 2. 三层检索与获取手段（按效率和可用性逐级升级）

1. **L1 快速联网检索（优先）**：
   - 使用宿主自带的 Web Search / Image Search 或公开可直连的素材库搜索入口，用至少 2 组中英文关键词交叉检索（如英文查 Pexels/Pixabay/Unsplash/Freesound/NASA，中文查官方机构与品牌原图）。
2. **L2 浏览器操作（Browser / Chrome DevTools MCP 等）**：
   - **强烈推荐在以下场景主动启用浏览器**：
     - 目标素材站依赖前端 JS 渲染（如 Pexels、Pixabay、Unsplash、Mixkit、Coverr、Freesound 等），普通文本检索拿不到高清原档直链；
     - 需要**可视化预览缩略图或播放片段**，肉眼确认无平台水印、构图合适、画质清晰（短边 ≥480px）、主体现身且与分镜匹配；
     - 单个站点网络受限（如 Wikimedia 出现 SSL/超时错误）时，切到浏览器检索其他可访问的免版税图库、视频库或官方站点并下载高清原文件。
   - 若宿主具备浏览器工具，可直接打开搜索页、筛选免费/竖屏/高清条件、查看原图或下载到本地项目临时目录。
3. **L3 Computer Use / 桌面交互（按需兜底）**：
   - 仅当 L1 无法直连且 L2 标准浏览器工具不可用（或需要本地交互式预览/下载）时，在用户授权范围内使用 Computer Use 完成检索与下载。

### 3. 合规与效率边界（硬约束）

- **严禁违规绕过**：不得绕过付费墙、账号强制登录墙、CAPTCHA / 人机验证或反爬挑战；遇到验证码或付费拦截立即更换其他公开来源。
- **严禁水印与高风险素材**：排除带平台/图库水印（如 Shutterstock、Getty、视觉中国预览水印、短视频平台角标）、严重模糊或图文不符的素材。
- **控制检索预算与网络短超时**：每个需要实材的目标尝试 **2–3 个不同来源**（例如免费图库 + 百科/档案库 + 官网/浏览器），找到合格高清无水印素材即停，避免在浏览器中无休止翻页消耗上下文与时间。通过命令行探测或拉取外部公开直链时**必须设置短超时**（例如 `curl --connect-timeout 8 --max-time 15`），单源超时或触发 TLS/连接异常（如 `SSL_ERROR_SYSCALL`）立即切源或转入 L2 浏览器 / `ai_fallback`，严禁无超时限制长时间空等。

---

## 四、本地入库与显式降级规则（Fallback）

1. **统一本地校验与入库**：无论通过 Web Search、浏览器还是 Computer Use 下载，均必须经本地媒体工具校验分辨率与解码、适配目标宽高比后再归档或入轨：
   - **真实照片**：`"$R" "$P" media image <源> <输出> --plan "$PLAN" --fit cover|contain`（横屏人物/合影进竖屏优先 `contain` 模糊底衬防裁脸），归档入 `cast/<人物>/`、`movie-set/<场景-光态>/`、`props/<道具-状态>/` 并执行 `"$R" "$P" scaffold manifests`；真实人物禁用 AI 修图改脸。单图运镜使用 `"$R" "$P" motion`（见 [操作手册](operations.md)），正常速度连播审查抖动与连续照片预警。
   - **真实视频**：`"$R" "$P" media video <源> <输出.mp4> --start <秒> --duration <秒>`；加 `--mode ref` 供分镜 `ref_videos` 参考动作/运镜，加 `--mode clip --plan "$PLAN" --register-shot <shot_id> --episode-dir projects/$P/episode-001` 直接注册成镜；抽高清关键帧用 `"$R" "$P" media frame`。
   - **真实音频**：`"$R" "$P" media audio <源> <输出.wav|.mp3> --start <秒> --duration <秒> --trim-silence` 提取干净片段，写入 `cast/<角色>/voice.mp3`、`ref_audios` 或直接混音。
2. **显式降级条件（`strategy: "ai_fallback"`）**：仅当满足以下任一真实障碍时才允许降级为 AI 生成：
   - 经多源（至少 2 个不同来源 / 2 组有效检索，含必要的浏览器检索尝试）仍找不到无水印、无明显侵权风险且短边 ≥480px 的清晰实材；
   - 所需特定视角/状态（如同一主体连续多表情、同一地标极端天气特定角度）确无合格实拍留存，且纯实拍无法支撑叙事；
   - 目标实材在多个公开来源均下载受限/失效。
   - **硬要求**：降级必须在 `media_sources.json` 中记录 `strategy: "ai_fallback"`、实际执行过的 `search_queries`、`retrieval_method` 与具体的 `fallback_reason`，并在最终验收报告与回复中如实告知用户，**禁止假称实拍或静默省略说明**。

---

## 五、`media_sources.json` 规范结构

`projects/$P/media_sources.json` 同时承载事实来源与素材来源决策（供 `asset-check` 校验及交付归档）：

```json
{
  "topic": "选题摘要",
  "verified_facts": [
    {"fact": "...", "source": "...", "url": "https://...", "checked_date": "YYYY-MM-DD"}
  ],
  "sourcing_decisions": [
    {
      "target": "movie-set/鱼嘴金刚堤航拍-晴日枯水",
      "media_type": "image",
      "strategy": "real_photo_to_video",
      "retrieval_method": "browser",
      "reason": "真实世界地标且用户要求航拍实景，优先用无水印实拍照片入库并驱动运镜",
      "search_queries": ["Dujiangyan Yuzui aerial Pexels", "都江堰 鱼嘴 实景 高清"],
      "source_url": "https://www.pexels.com/photo/...",
      "local_path": "projects/<P>/movie-set/鱼嘴金刚堤航拍-晴日枯水/set1.png",
      "license_or_note": "Pexels Free License"
    },
    {
      "target": "audio/kitten_meow_sfx",
      "media_type": "audio",
      "strategy": "real_direct",
      "retrieval_method": "browser",
      "reason": "真实小猫叫声拟音通过 Freesound 浏览器试听筛选后下载裁剪",
      "search_queries": ["kitten begging meow CC0 site:freesound.org"],
      "source_url": "https://freesound.org/people/.../sounds/...",
      "local_path": "projects/<P>/episode-001/audio_refs/kitten_begging.wav",
      "license_or_note": "CC0 1.0"
    },
    {
      "target": "props/四六分水模型-枯水态",
      "media_type": "image",
      "strategy": "ai_generated",
      "reason": "3D水力学发光流线原理演示自然界无法实拍，使用已选生图适配器生成标准模型图"
    },
    {
      "target": "movie-set/鱼嘴金刚堤航拍-汛期洪水",
      "media_type": "image",
      "strategy": "ai_fallback",
      "retrieval_method": "browser",
      "reason": "需要与枯水期实拍完全同机位的汛期洪水对照，优先检索实拍但无同角度无水印高清图",
      "search_queries": ["Dujiangyan flood aerial Pexels Pixabay", "都江堰 汛期 泄洪 高清 实拍"],
      "fallback_reason": "经 Pexels、Pixabay 与 Wikimedia 浏览器检索，汛期图多带新闻台标/平台水印或视角偏离主轴，故以实拍枯水底图为基础做受控AI状态编辑",
      "local_path": "projects/<P>/movie-set/鱼嘴金刚堤航拍-汛期洪水/set2.png"
    }
  ]
}
```

### 字段说明
- `strategy` 合法枚举值：
  - `user_attachment`：直接使用用户上传的附件素材（须填 `local_path`）
  - `real_direct`：真实图片（含 `"$R" "$P" motion` 直出）、真实视频直剪（`"$R" "$P" media video --mode clip`）或真实音频直接混音（须填 `source_url` 与存在的 `local_path`）
  - `real_photo_to_video`：真实无水印照片归档入三库，由已选视频适配器 `i2v`/`r2v` 赋予自然运镜与动态（须填 `source_url` 与存在的 `local_path`）
  - `real_ref_to_ai`：真实视频（`ref_videos`）或真实音频（`ref_audios` / `voice.mp3`）作为动作、运镜或音色参考驱动 AI 渲染（须填 `source_url` 与存在的 `local_path`）
  - `ai_generated`：虚构、原理动画、历史复原、抽象视觉、通用旁白等本应由 AI 生成的内容（须填 `reason`）
  - `ai_fallback`：本应优先真实素材，但经多源检索确无合格无水印实材后显式降级为 AI 生成（须填非空 `search_queries` 与 `fallback_reason`）
- `retrieval_method`（推荐填写）：`web_search`、`browser`、`computer_use`、`user_attachment`、`local_cache`。

> 若整个 `documentary` 或含“实拍/航拍/真实/历史影像/原声”字样需求的短片确实完全不存在可拍摄的现实对象（例如远古恐龙、黑洞内部、纯数学抽象），可在 `media_sources.json` 顶层显式填写 `"real_media_not_applicable_reason": "..."` 说明依据。
