# 真实素材与 AI 生成决策指南

制作三库资产（`cast/`、`movie-set/`、`props/`）、关键帧及音视频轨道前，**先逐项判断“该找真实素材还是用 AI 生成”**，并将决策写入 `projects/$P/media_sources.json` 的 `sourcing_decisions`（由 `asset_check.py` 在 `compile` 和 `render` 阶段校验）。禁止为了省事或追求“统一画风”而未经检索直接用 AI 伪造可实拍的真实地标、人物、新闻或原声；也禁止为了凑实材而硬塞低质水印图或破坏虚构/原理动画的视觉连贯性。

---

## 一、总判定原则（按优先级）

1. **用户明确指令优先**：用户指定“实拍 / 航拍 / 真实照片 / 历史影像 / 原声 / 实录”的段落，必须先检索真实素材；用户指定“动画 / 3D 拆解 / 风格化 / 二次元 / 脑洞短剧”的段落，直接用 AI 生成。
2. **用户附件优先**：用户上传的图片、视频、音频直接归档入三库或轨道，不无故重绘。
3. **真实世界可验证对象 → 优先真实素材**：现实中真实存在且观众会用真实记忆对照的对象（地标建筑、地理风貌、公众人物、历史照片/影像、新闻现场、真实在售产品、真实实验或自然奇观），优先检索无水印、清晰度达标的真实素材。
4. **不可实拍或虚构创意对象 → 直接 AI 生成**：虚构角色与短剧场景、无影像留存的古代场景复原、3D 原理拆解/剖面/流体/微观/宇宙可视化、未来/科幻/超现实视觉、风格化海报封面主视觉，直接走 OpenAI 生图 + HappyWan 渲染。
5. **混合策略优于“全真”或“全 AI”**：同一部短片可按镜头/资产混编——例如科普片用**真实航拍地标（实材） + 3D 物理原理模型动画（AI） + 真实结尾对照实景（实材）**，兼顾真实可信度与视觉解释力。

---

## 二、分模态（图片 / 视频 / 音频）判定矩阵

| 模态 | 优先检索真实素材（`real_*`） | 混合方案（`real_photo_to_video` / `real_ref_to_ai`） | 直接 AI 生成（`ai_generated`） |
|---|---|---|---|
| **图片（Photo / 参考底图）** | 真实地标与自然风景、历史老照片与档案、真实公众人物肖像、新闻现场、真实品牌产品实物。用 `media_prep.py image` 适配比例入三库（真实人物**禁用** `openai images edit` 改脸）。 | 以无水印实拍照片入 `movie-set/` 或 `props/`，驱动 HappyWan `i2v`/`r2v` 生成运镜与动态水流/光影；或用 `kenburns.py` 直接生成平滑推拉摇移镜头（人脸保真或防审核拒答首选）。 | 虚构人物三视图、短剧虚构场景、古代历史复原、3D 原理沙盘/剖面图、微观/科幻/抽象概念、强构图反差封面主视觉（统一经 `spark <P> image generate\|edit`）。 |
| **视频（Video 片段）** | 真实航拍地标、真实新闻/采访/发布会、真实体育/自然灾害/科学实验实录、公开无水印纪录片素材（Wikimedia Commons、政府/科教公开档案、CC0 素材库）。用 `media_prep.py video --mode clip --register-shot` 直剪入轨。 | 找不到可直接成镜的高清竖版实拍视频时，用实拍横版视频通过 `--mode ref` 写入 `ref_videos` 给 HappyWan `r2v` 参考运镜和物理运动；或抽高清关键帧 `media_prep.py frame` 入三库再驱动生成。 | 找不到无水印实拍视频且无法用实拍照片动效覆盖的镜头、以及全部虚构剧情表演、3D 物理机理动画、跨时空创意转场（HappyWan 渲染）。 |
| **音频（Audio 声轨）** | 真实人物原声/演讲/采访金句、标志性历史录音、强真实感现场实录环境声（若可无水印获取）或明确授权/CC0 音乐。用 `media_prep.py audio` 提取修剪，写入 `cast/<角色>/voice.mp3`、`ref_audios` 或直接混音。 | 用真实原声短片作音色参考（`--image-voice` / `--video-voice`）驱动角色表演镜头，保持口型与真实声线接近。 | 通用科普/纪录片普通话旁白（`bl speech synthesize`）、虚构短剧原生对白（HappyWan 生成）、无版权风险的本地合成或授权氛围配乐与通用拟音。 |

---

## 三、真实素材检索与显式降级规则（Fallback）

当某项资产/镜头被判定为**应优先真实素材**时，执行以下流程：

1. **实际联网检索**：使用多组中英文关键词检索公开无水印来源（优先 Wikimedia Commons、权威机构/博物馆/科教公开图库、CC0/公有领域影像与新闻原图），排除明显平台水印、低分辨率（短边 `<480px`）、严重模糊或图文不符的素材。
2. **本地校验与入库**：下载后必须用 `media_prep.py image|video|audio|frame` 校验尺寸、裁切/模糊底衬适配目标宽高比（横屏人物/合影进竖屏优先 `--fit contain` 防裁脸），归档到 `cast/`、`movie-set/`、`props/` 并运行 `spark <P> scaffold manifests`（或 `--register-shot` 直剪入轨）。
3. **显式降级条件（`strategy: "ai_fallback"`）**：仅当满足以下任一真实障碍时才允许降级为 AI 生成：
   - 经至少 2 组有效检索仍找不到无水印、无明显侵权风险且短边 ≥480px 的清晰实材；
   - 所需特定视角/状态（如同一地标的极端汛期特定角度）确无实拍留存，且纯实拍照片无法支撑叙事；
   - 目标实材下载源受限/失效且无替代公开镜像。
   - **硬要求**：降级必须在 `media_sources.json` 中记录 `strategy: "ai_fallback"`、实际执行过的 `search_queries` 与具体的 `fallback_reason`，并在最终验收报告与回复中如实告知用户，**禁止假称实拍或静默省略说明**。

---

## 四、`media_sources.json` 规范结构

`projects/$P/media_sources.json` 同时承载事实来源与素材来源决策（供 `asset_check.py` 校验及交付归档）：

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
      "reason": "真实世界地标且用户要求航拍实景，优先用无水印实拍照片入库并驱动运镜",
      "search_queries": ["Dujiangyan Yuzui aerial Wikimedia Commons", "都江堰 鱼嘴 实景 高清"],
      "source_url": "https://commons.wikimedia.org/wiki/File:...",
      "local_path": "projects/<P>/movie-set/鱼嘴金刚堤航拍-晴日枯水/set1.png",
      "license_or_note": "CC BY-SA 4.0"
    },
    {
      "target": "props/四六分水模型-枯水态",
      "media_type": "image",
      "strategy": "ai_generated",
      "reason": "3D水力学发光流线原理演示自然界无法实拍，使用OpenAI生成标准模型图"
    },
    {
      "target": "movie-set/鱼嘴金刚堤航拍-汛期洪水",
      "media_type": "image",
      "strategy": "ai_fallback",
      "reason": "需要与枯水期实拍完全同机位的汛期洪水对照，优先检索实拍但无同角度无水印高清图",
      "search_queries": ["Dujiangyan flood aerial Wikimedia", "都江堰 汛期 泄洪 高清 实拍"],
      "fallback_reason": "检索到的汛期图多带新闻台标/平台水印或视角偏离鱼嘴主轴，故以实拍枯水底图为基础做受控AI状态编辑",
      "local_path": "projects/<P>/movie-set/鱼嘴金刚堤航拍-汛期洪水/set1.png"
    },
    {
      "target": "audio/narration",
      "media_type": "audio",
      "strategy": "ai_generated",
      "reason": "科普解说旁白无特定历史原声要求，使用 bl speech synthesize 合成普通话配音"
    }
  ]
}
```

### `strategy` 合法枚举值
- `user_attachment`：直接使用用户上传的附件素材（须填 `local_path`）
- `real_direct`：真实图片（含 `kenburns.py` 直出）、真实视频直剪（`media_prep.py video --mode clip`）或真实音频直接混音（须填 `source_url` 与存在的 `local_path`）
- `real_photo_to_video`：真实无水印照片归档入三库，由 HappyWan `i2v`/`r2v` 赋予自然运镜与动态（须填 `source_url` 与存在的 `local_path`）
- `real_ref_to_ai`：真实视频（`ref_videos`）或真实音频（`ref_audios` / `voice.mp3`）作为动作、运镜或音色参考驱动 AI 渲染（须填 `source_url` 与存在的 `local_path`）
- `ai_generated`：虚构、原理动画、历史复原、抽象视觉、通用旁白等本应由 AI 生成的内容（须填 `reason`）
- `ai_fallback`：本应优先真实素材，但经检索确无合格无水印实材后显式降级为 AI 生成（须填非空 `search_queries` 与 `fallback_reason`）

> 若整个 `documentary` 或含“实拍/航拍/真实/历史影像/原声”字样需求的短片确实完全不存在可拍摄的现实对象（例如远古恐龙、黑洞内部、纯数学抽象），可在 `media_sources.json` 顶层显式填写 `"real_media_not_applicable_reason": "..."` 说明依据。
