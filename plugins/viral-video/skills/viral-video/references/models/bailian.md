# bailian 选型说明

[百炼视频 CLI](https://help.aliyun.com/zh/model-studio/cli/video) 在 ref 路径通过 image-voice 和 video-voice 逐位置配对。先数视觉槽位，再决定驱动片段和参考音色能否同时传入。[HappyWan 示例](https://help.aliyun.com/zh/model-studio/happywan-video-generation-prompt-guide)可作为对话及节奏试样依据。说明人物、引用编号、谁发声和何时停止。不能从示例推断毫秒级精度。

[Wan 3.0](https://help.aliyun.com/zh/model-studio/wan3-video-generation-guide)的服务端组合范围大于本项目 CLI 路径。当前 ref 命令不发送负向提示词，严格需求应改方案。Wan 2.7 HTTP 逐任务选具体 ID，本适配器只给首张参考图绑定声音。ASR 已对照 bl speech recognize 和官方模型页改为 Flash，旧配置显式值仍由 Agent 核对。

| 配置 | 通道 | 接口 | 型号及候选资料 | 核查重点 |
|---|---|---|---|---|
| `happywan` | bl_cli | video | [happywan](https://help.aliyun.com/en/model-studio/happywan-guide)、[happywan-prime](https://help.aliyun.com/en/model-studio/happywan-prime) | 配对槽位传递音频，可参考节奏与音色，精度待审片 |
| `happywan_prime` | bl_cli | video | [happywan-prime](https://help.aliyun.com/en/model-studio/happywan-prime)、[happywan](https://help.aliyun.com/en/model-studio/happywan-guide) | 配对槽位传递音频，可参考节奏与音色，精度待审片 |
| `wan30` | bl_cli | video | [wan3.0-video](https://help.aliyun.com/en/model-studio/wan3-0-video)、[wan3.0-video-prime](https://help.aliyun.com/en/model-studio/wan3-0-video-prime) | CLI 按视觉槽位配音，首尾帧与全模态参考分开 |
| `wan27` | dashscope_http | video | [wan2.7-r2v](https://help.aliyun.com/en/model-studio/wan2-7-r2v)、[wan2.7-i2v-2026-04-25](https://help.aliyun.com/en/model-studio/wan2-7-i2v)、[wan2.7-t2v-2026-04-25](https://help.aliyun.com/en/model-studio/wan2-7-t2v) | 按生成类型选 ID，仅首张参考图绑定 reference_voice |
| `bailian_image` | bl_cli | image, edit | [qwen-image-3.0](https://help.aliyun.com/en/model-studio/qwen-image-3-0)、[qwen-image-2.1-pro](https://help.aliyun.com/en/model-studio/newly-released-models) | 图像生成与编辑，检查中文字形和产品几何 |
| `cosyvoice` | bl_cli | speech | [cosyvoice-v3.5-flash](https://help.aliyun.com/en/model-studio/cosyvoice-v3-5-flash)、[cosyvoice-v3-flash](https://help.aliyun.com/en/model-studio/cosyvoice-v3-flash) | 核对 voice 与模型代际匹配，试听音色与停顿 |
| `bailian_tts` | bl_cli | speech | [qwen-audio-3.1-tts-flash](https://help.aliyun.com/en/model-studio/qwen-audio-3-1-tts-flash)、[qwen-audio-3.0-tts-flash](https://help.aliyun.com/en/model-studio/qwen-audio-3-0-tts-flash) | 先试听方言、重音，CLI 未开放的控制不可假设 |
| `qwen_tts` | dashscope_http | speech | [qwen3-tts-flash](https://help.aliyun.com/en/model-studio/qwen3-tts-flash)、[qwen-tts-flash](https://help.aliyun.com/en/model-studio/model-pricing) | HTTP 语音合成，确认音色与语言，按实际时长规划 |
| `omni` | bl_cli | review | [qwen3.8-omni-flash](https://help.aliyun.com/en/model-studio/qwen-omni)、[qwen3.5-omni-flash](https://help.aliyun.com/en/model-studio/qwen3-5-omni-flash) | 音视频审查建议，无法代替正式音轨逐帧验收 |
| `qwen` | bl_cli | continuity, text | [qwen4-max](https://help.aliyun.com/en/model-studio/qwen4-max)、[qwen3.8-max](https://help.aliyun.com/en/model-studio/qwen3-8-max) | 文本创作与连续性，核查依据 |
| `bailian_asr` | bl_cli | asr | [qwen-audio-3.1-asr-flash](https://help.aliyun.com/en/model-studio/qwen-audio-3-1-asr-flash)、[fun-asr](https://help.aliyun.com/en/model-studio/fun-asr) | 短音频识别，长录音另核异步模型，不据此判断说话人身份 |
