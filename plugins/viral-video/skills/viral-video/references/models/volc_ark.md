# volc_ark 选型说明

[Seedance 2.5/2.6](https://docs.volcengine.com/docs/ark/seedance-2-5-and-2-6?lang=zh)的参考数量随版本变化。普通版和 Flash 分开预估。CLI 与 HTTP 即便型号相同也不能交换上传假设。HTTP 可嵌入本地图片和音频，视频要使用远程参考。CLI 可能上传本地素材，先确认授权。

将主体、摄影机路径和动作时间分别写清。首尾帧、编辑、延长和自由参考的参数组合不同。参考路径的首张图不能保证逐像素锁首帧。多语言演唱示例只说明可以尝试，不保证对齐外部音节。[CLI 说明](https://docs.volcengine.com/docs/ark/chat-and-generation?lang=en)中不同套餐的语音权限需单独确认。

| 配置 | 通道 | 接口 | 型号及候选资料 | 核查重点 |
|---|---|---|---|---|
| `arkcli_video` | ark_cli | video | [doubao-seedance-2-6-261215](https://docs.volcengine.com/docs/ark/model-list)、[doubao-seedance-2-5-260628](https://docs.volcengine.com/docs/ark/seedance-2-5-and-2-6?lang=zh) | 全模态参考，可独立参考音频，CLI 会上传本地文件 |
| `arkcli_video_fast` | ark_cli | video | [doubao-seedance-2-6-flash-261215](https://docs.volcengine.com/docs/ark/model-list)、[doubao-seedance-2-5-flash-261115](https://docs.volcengine.com/docs/ark/seedance-2-5-and-2-6?lang=zh) | 全模态参考，可独立参考音频，CLI 会上传本地文件 |
| `seedance25` | ark_cli | video | [doubao-seedance-2-5-260628](https://docs.volcengine.com/docs/ark/seedance-2-5-and-2-6?lang=zh)、[doubao-seedance-2-6-261215](https://docs.volcengine.com/docs/ark/model-list) | 全模态参考，可独立参考音频，CLI 会上传本地文件 |
| `seedance25_fast` | ark_cli | video | [doubao-seedance-2-5-flash-261115](https://docs.volcengine.com/docs/ark/seedance-2-5-and-2-6?lang=zh)、[doubao-seedance-2-0-fast-260128](https://docs.volcengine.com/docs/ark/seedance-2-0) | 全模态参考，可独立参考音频，CLI 会上传本地文件 |
| `seedance2` | ark_http | video | [doubao-seedance-2-6-261215](https://docs.volcengine.com/docs/ark/model-list)、[doubao-seedance-2-5-260628](https://docs.volcengine.com/docs/ark/seedance-2-5-and-2-6?lang=zh) | HTTP 可内嵌本地图片与音频，视频需远程 URL；检查编码后的请求体大小 |
| `arkcli_image` | ark_cli | image, edit | [doubao-seedream-5-5-261028](https://docs.volcengine.com/docs/ark/seedream-5-5)、[doubao-seedream-5-0-pro-260628](https://docs.volcengine.com/docs/ark/model-list) | 图像生成与编辑，核对比例、人物与参考图一致性 |
| `arkcli_speech` | ark_cli | speech | [doubao-seed-tts-2.0](https://docs.volcengine.com/docs/ark/agent-plan-enterprise-feature-release)、[doubao-seed-audio-1-5-261128](https://docs.volcengine.com/docs/ark/seed-audio-1-5) | 需对应 Agent Plan 权限，确认 speaker |
| `arkcli_review` | ark_cli | review | [doubao-seed-2-2-turbo-261215](https://docs.volcengine.com/docs/ark/coze-seed-2-2-turbo)、[doubao-seed-2-1-pro-260915](https://docs.volcengine.com/docs/ark/model-list?lang=zh) | 多模态审片，确认实际发送的视频与声音 |
| `arkcli_chat` | ark_cli | continuity, text, search | [doubao-seed-2-2-turbo-261215](https://docs.volcengine.com/docs/ark/coze-seed-2-2-turbo)、[doubao-seed-2-1-pro-260915](https://docs.volcengine.com/docs/ark/model-list?lang=zh) | 文本、连续性与检索，检查来源与时效 |
