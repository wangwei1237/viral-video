# 自适应 ASS 字幕设计与视觉避让

仅在 `creative_plan.json` 启用字幕（`subtitles: true`）、存在对白或旁白且 `resolved_style.json` 的 `subtitle.renderer == "ass"` 时执行。无需用户选样。`PLAN` 与 `MASTER` 均使用绝对路径，在新建的交付目录（`cd "$DELIV"`）内执行。需已安装 Python Pillow 与含 `libass` 滤镜的 FFmpeg；可用 `fc-list :lang=zh family` 或系统字体册确认可用中文字体，确保试渲染无缺字方块。

1. **拟定三套差异化候选**：阅读 `config/subtitle_presets.json` 的 `order`，按题材、年代、情绪与受众选定三套候选样式；如需自定义覆盖，可在当前交付目录写入 `subtitle_candidates.json`（如 `{"warm":["STSong",34,"FFF2DC",false]}`，四项依次为字体名、短边 720 基准画布字号 `28–40`、六位十六进制 RGB 颜色、是否粗体）。保持克制耐看，不做花哨浮层。
2. **抽帧测光与对比图渲染**：执行 `"$R" "$P" subtitles "$PLAN" "$MASTER" preview`。系统自动对每条字幕时间中点抽帧测量安全区灰度均值与标准差，计算推荐纵坐标 `y`、描边与阴影，并输出主体抽检页 `preview/subjects*.png`（每页最多 15 帧）及三列候选对比图 `preview/compare.png`（最多均匀抽取 8 条实帧渲染 ASS 效果）。注意重跑 `preview` 会重置 `subtitle_plan.json`，人工微调前先完成初评。
3. **逐条视觉避让核查**：由宿主 Agent 直接查看 `preview/subjects*.png` 与 `preview/compare.png`，逐条判断字幕是否遮挡人脸、嘴部、手部动作、关键道具、产品主体或画面内固有文字；运动镜头补查起止帧。若存在遮挡或高反差背景难以辨认，编辑 `subtitle_plan.json` 对应 `cues` 的 `y`（720×1280 竖屏安全范围 `180–990`，默认 `968`）、`outline`（`1–4`）和 `shadow`（`0–2`）。坚持“一场戏固定一个高度”，宁可整场统一上移也不要逐句上下跳动。
4. **六维实测评分与定稿**：在 `subtitle_plan.json` 的 `scores` 中填入三套候选各自的六项实测得分数组（依次为：可读性25、风格协调20、主体避让20、美感15、手机阅读体验10、全片一致性10），淘汰任何缺字或遮脸方案，将最优方案名填入 `selected`，并在 `reason` 写明具体视觉依据（未看实图严禁伪造评分）。
5. **应用与成片复验**：执行 `"$R" "$P" subtitles "$PLAN" "$MASTER" apply` 生成 `speech.ass`（后续执行 `"$R" "$P" run delivery "$MASTER"` 时亦会自动校核并应用该 `subtitle_plan.json`，无需重跑视频渲染）。导出后抽帧复核成片字幕时序、位置一致性以及 `final_clean.mp4` 的零字纯净度。
