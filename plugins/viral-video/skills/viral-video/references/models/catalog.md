# 模型与调用契约核查表

核查快照为 2026-12-31。覆盖 29 个内置配置、47 个默认或候选 ID。外部 command 随本机配置变化。型号链接指向厂商文档、版本目录或官方 CLI。文档提及只用于定位，不能证明当前账户仍可调用，尤其是旧版本和候选。未运行付费生成或真实效果基准。

| 厂商 | 查阅入口 | 本机检查 |
|---|---|---|
| 百炼 | [视频与语音](bailian.md) | bl 2.32.0 的 video generate/ref、image generate/edit、speech synthesize/recognize、text chat、omni |
| 火山方舟 | [Seedance 与 Seed 系列](volc_ark.md) | arkcli 1.0.106 的 +gen、+chat |
| MiniMax | [H3、Hailuo 与语音](minimax.md) | mmx 1.0.31 的 video generate、image generate、speech synthesize/transcribe、text chat、search query |
| OpenAI | [图像与文本](openai.md) | openai 1.66.1 的 images generate/edit、responses create |

命令核查覆盖上述 19 个入口及核心参数的 --help。HTTP 与 CLI 的请求构造、响应解析和任务恢复用离线夹具验证。帮助文本不能证明服务端接受任意模型与参数组合。运行时先查 [能力定义](capabilities.md)，再按[选模步骤](selection.md)执行。
