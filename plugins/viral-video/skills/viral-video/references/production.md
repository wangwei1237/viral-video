# 视听时间轴与双版唯一导出协议

`PLAN` 为项目 `creative_plan.json` 绝对路径，`MASTER` 为完成剪辑、音效、调色及混音的无字幕母版绝对路径（宽高比须与计划一致，默认 9:16）。每轮后期使用全新的交付目录（如 `DELIV=projects/$P/episode-001/delivery-v1`），后续 `run timeline`、`run subtitle`、`subtitles`、`run delivery` 及对应 `finish` 命令**统一先 `cd "$DELIV"`**，保持交付物与相对路径整洁隔离。

1. **导入初版时间轴**：母版完成后听看实测语音起止，在 `$DELIV` 写 UTF-8 `speech.srt`（纯无字幕作品可省）。**导入前先预检 `speech.srt`**：每条严格 `≤14` 个字符（**含空格与标点**），禁止 `{}\<>` 控制符，且时间轴不重叠、不超过母版时长；长句按语义再切。执行 `"$R" "$P" run timeline "$MASTER"`（仅初始化一次，生成 `timeline.json` 与 `resolved_style.json`）。
2. **校准段落与重音对照**：为 `timeline.json` 的 `segments` 每条核对 `shot`、`s`/`e`（实测语音起止）、`voice`（完整文本）、`accent`（重音绝对秒数，未强调用句首）、`sfx`（如 `[{"time":0.2,"asset":"click.wav","on_accent":true}]`）与 `music`。发现音画不同步时先回修母版音轨，再在新交付目录重建时间轴。
3. **配置渲染器字幕参数**：阅读 `resolved_style.json`。当 `renderer == "html"`（如千禧年广告花字）时，在每条 `subtitle` 中按风格包规范填写短文案、`pal`、`rib`、`y`、`stickers`（默认从 `accent` 弹入至 `e`，起点与重音偏差 `≤100ms`）；当 `renderer == "ass"` 时以 `voice` 原话为准。
4. **同步字幕与自适应预览**：执行 `"$R" "$P" run subtitle "$MASTER"` 生成同步后的 `speech.srt`（及 HTML 路径下的 `y2k_cues.json`）。仅在 `renderer == "ass"` 时按 `references/subtitle_design.md` 执行 `"$R" "$P" subtitles "$PLAN" "$MASTER" preview` 完成三套候选视觉评审与打分；`html` 和 `none` 不跑 ASS 流程。
5. **唯一双版成片导出**：执行 `"$R" "$P" run delivery "$MASTER"`（ASS 路径自动生成 `speech.ass` 并烧录发行版，同时导出同帧数、同音轨的零字幕干净母版 `final_clean.mp4` 与发行版 `final.mp4`，自动运行编解码与规格校验，写出并输出 `render_report.json`，其中 `fallback` / `fallback_reason` 会显式标明是否发生降级）。浏览器不可用时 HTML 花字按 `subtitle_options.allow_fallback`（默认 `true`）降级为 `pillow-simplified`，Agent 须核查返回报告并如实告知差异。返工一律新建交付目录，禁止覆盖历史版本。
