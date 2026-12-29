# openai 选型说明

[官方 CLI](https://github.com/openai/openai-cli)对应 images generate/edit 和 responses create。图像参数检查参考顺序、比例转换、输出路径和版本。未指定模型时记为 cli-default，不推断收费型号。生成产品图需核对几何、文字与包装，精确图文可选本地排版。

文本通道负责受托创意、脚本或连续性建议。核对 [Responses 型号能力](https://developers.openai.com/api/docs/models/gpt-6.3-astra)与本项目实际发送模态，不能由服务支持多模态推断适配器已接入视频生成。

| 配置 | 通道 | 接口 | 型号及候选资料 | 核查重点 |
|---|---|---|---|---|
| `openai` | openai_cli | image, edit | [gpt-image-2.6-sunburst](https://developers.openai.com/api/docs/models/gpt-image-2.6-sunburst)、[gpt-image-2.5-sunburst](https://developers.openai.com/api/docs/guides/image-prompting) | images generate/edit 未指定 ID 时由 CLI 决定，需核对实际返回 |
| `openai_text` | openai_cli | text, continuity | [gpt-6.3-astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra)、[gpt-6.2-sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol) | Responses 文本任务，脚本与连续性由 Agent 复核 |
