# 视听时间轴与唯一导出入口

V 为本技能目录，PLAN 为项目 creative_plan.json，MASTER 为完成剪辑、音效、调色及混音的无字母版（宽高比须与计划一致，默认 9:16），均使用绝对路径。每轮使用新的交付目录（如 `DELIV=projects/$P/episode-001/delivery-v1`），后续 `run timeline`、`run subtitle`、`subtitle_designer.py`、`run delivery` 及对应 `finish` 命令**统一先 `cd "$DELIV"`**，保持相对路径与工作目录一致。

1. 脚本阶段先在镜头表按段绑定 shot、对白/旁白、重音、字幕、音效和音乐压低。按此剪辑并混音。母版完成后听看实测语音起止，在 `$DELIV` 写 UTF-8 `speech.srt`（无字幕可省）。**导入前先预检 `speech.srt`**：每条严格 `≤14` 个字符（**含空格与标点**），禁止 `{}\<>` 控制符，且时间轴不重叠、不超过母版时长；花字长句按语义再切。执行 `"$R" "$P" run timeline "$MASTER"`，只导入一次。使用 timeline.json 作为定稿来源。旧项目在新目录导入，保留原始文件。
2. 为 segments 每条填写 shot、sfx 和 music（sfx 为数组，如 [{"time":0.2,"asset":"click.wav","on_accent":true}]，time 为绝对秒；music 记实际素材与压低区间，未用可空），s/e 为原话范围，voice 为完整文本，accent 是实际重音绝对秒数，未强调用句首。音效、音乐和镜头字段是制作对照记录，脚本不会重新混音。发现不同步先修剪辑或音轨，然后在新目录重建时间轴。无对白的纯视觉片保留镜头表，无需伪造语音。
3. 阅读 resolved_style.json。html 时在每条 subtitle 中按包内规范填短文案、pal、rib、y、stickers，默认从 accent 弹入至 e，也可加绝对秒 s/e，起点与重音偏差≤100ms。禁止改写价格单位或漏掉必要信息。已有花字 cues 可按原话对齐后转入 subtitle。ASS 以 voice 原话为准。
4. 执行 `"$R" "$P" run subtitle "$MASTER"` 生成最终 SRT 和适用的花字 cues。只在 renderer=ass 时按 references/subtitle_design.md 完成预览、审片和评分。html 和 none 不跑 ASS 流程。
5. 唯一导出命令为 `"$R" "$P" run delivery "$MASTER"`。核对 render_report.json、两个版本时长、逐镜视听和风格包专项要求。浏览器不可用时允许简化花字并明示差异，不把简化版称作 HTML。实测失败不得声称通过。返工保留旧版，勿覆盖。
