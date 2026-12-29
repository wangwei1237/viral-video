# minimax 选型说明

[官方 CLI](https://github.com/MiniMax-AI/cli)与[视频 V2](https://platform.minimax.io/docs/api-reference/video-generation-v2-create)分开核对。当前 H3 路径采用保守上限 9 张图、3 段视频和 3 条音频，声音参考需同时有图或视频。超限改素材方案后再提交。首尾帧和全模态参考分开。720P 请求映射为 768P，1080P 映射为 2K，费用要按实际规格复核。

Hailuo 按旧版 CLI 合约处理，Fast 只用于图生。图像编辑显式选择 H3-Image，不能通过 image-01 自动切换。ASR 和搜索核查的是 CLI 协议。搜索结果需查阅原始来源。

| 配置 | 通道 | 接口 | 型号及候选资料 | 核查重点 |
|---|---|---|---|---|
| `mmx_video` | mmx_cli | video | [MiniMax-H3](https://platform.minimax.io/docs/api-reference/video-generation-v2-create)、[MiniMax-Hailuo-2.3](https://github.com/MiniMax-AI/cli/blob/main/src/commands/video/generate.ts) | H3 参考素材与首尾帧互斥，音频需视觉参考 |
| `mmx_hailuo` | mmx_cli | video | [MiniMax-Hailuo-2.3](https://github.com/MiniMax-AI/cli/blob/main/src/commands/video/generate.ts)、[MiniMax-Hailuo-2.3-Fast](https://github.com/MiniMax-AI/cli/blob/main/src/commands/video/generate.ts) | 传统文生、图生，Fast 仅图生，禁止隐式切换模型 |
| `mmx_image` | mmx_cli | image, edit | [MiniMax-H3-Image](https://platform.minimax.io/docs/api-reference/api-overview)、[image-01](https://platform.minimax.io/docs/api-reference/api-overview) | H3-Image 多图编辑注意输入顺序 |
| `mmx_speech` | mmx_cli | speech | [speech-2.8-hd](https://platform.minimax.io/docs/api-reference/api-overview)、[speech-2.6-hd](https://platform.minimax.io/docs/api-reference/api-overview) | 按角色核对 speaker 与表达，试听跨句衔接 |
| `mmx_text` | mmx_cli | continuity, text | [MiniMax-M4](https://platform.minimax.io/docs/guides/text-generation)、[MiniMax-M3.1-Flash](https://platform.minimax.io/docs/guides/text-generation) | 文本创作与连续性，复核指令遵循 |
| `mmx_asr` | mmx_cli | asr | [asr-1.0](https://github.com/MiniMax-AI/cli) | CLI 转写，核对专名与时间戳 |
| `mmx_search` | mmx_cli | search | [搜索命令](https://github.com/MiniMax-AI/cli) | CLI 检索服务，无固定生成模型 ID |
