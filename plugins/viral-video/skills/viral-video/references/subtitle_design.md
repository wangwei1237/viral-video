# 自主字幕设计

仅在计划启用字幕且有语音时执行。无需用户选样。V、PLAN、MASTER 均为绝对路径，在新交付目录执行。准备纯文本 speech.srt，须有 Python Pillow 和 FFmpeg ass 滤镜。用 fc-list :lang=zh family 或系统字体册核对中文字体。确认试渲染无缺字、无意外回退。

1. 读 config/subtitle_presets.json 的 order，按题材、年代、情绪、受众自定三套差异明确的候选。可在交付目录用 subtitle_candidates.json 覆盖任一预设，如 {"warm":["STSong",34,"FFF2DC",false]}。四项为字体、短边 720 基准画布（默认 720×1280，横屏 16:9 为 1280×720）设计字号 28–40、RGB、粗体。保持克制，不做花字。人文可选宋体，科技倾向冷白，喜剧可加粗，最终以实拍效果为准。
2. 执行 `python3 -B "$V/scripts/subtitle_designer.py" "$PLAN" "$MASTER" preview`。脚本取每条中点测灰度均值和标准差，建议位置、描边、阴影，按时间均匀抽最多8条试渲染。检查 preview/subjects*.png（每页15条，逐行排列）和 preview/compare.png（三列依 candidates，行依 sample_ids）。补看未覆盖的极亮、暗、运动和转场帧。重跑 preview 会重建计划，先保留人工调整。
3. 由 Agent 视觉判断每条是否遮脸、嘴、手、视线、产品、图表、场景文字及平台控件。脚本未自动识别人脸。对运动镜头补查起末帧。编辑 subtitle_plan.json 中对应 cues 的 y（中心纵坐标180–990，默认968），outline（1–4）和 shadow（0–2）。以一场一位置为主，宁可整场挪动也不要逐句跳动。高亮或复杂背景加强深描边。避让仍失败则缩短断句或换构图。
4. 在 scores 填入每个候选名对应的六项实际得分数组，依次为可读性25、风格协调20、主体避让20、美感15、手机阅读10、一致性10。淘汰遮挡、缺字和不可读方案，selected 填最适合的候选名，reason 简记视觉依据。看不到图时不得伪造评分。三套均不合适时修改候选并重新预览。
5. 执行 `python3 -B "$V/scripts/subtitle_designer.py" "$PLAN" "$MASTER" apply` 生成 speech.ass。在预览帧上用 FFmpeg ass 滤镜按实际时间复查所有被移动的字幕，再运行 deliver.py（自动重复 apply）。成片复查字幕时序、全片一致性和干净版，无需重渲染 HappyWan。修改母版、SRT 或创意配置后重新 preview。
