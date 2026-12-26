# 模型架构：Adapter → Provider → Model 三层解耦

模型执行子系统采用严格自上而下的三层树状结构，同层模块零互调：

1. **Modality Adapter 层（模态契约适配层：`viral_video/adapters/{router,video,multimodal,review}.py`）**
   面向顶层应用编排暴露单一门面，按输入输出模态（`video` / `multimodal` / `review`）统一完成参数校验、调用前文件快照与调用后物理媒体核验、多角色声线裁剪、六维审片量表与一票否决解析。
2. **Provider Transport 层（厂商通信底座：`viral_video/adapters/providers/`）**
   收敛各厂商平台的鉴权、文件上传、传输通道（标准库 HTTP / 原生 CLI / 外部进程）与统一脱敏调用日志 `episode-NNN/logs/model_calls.jsonl`：
   - `bailian`（阿里云百炼 / DashScope）：统一管理纯 Python `bl` CLI 调用、OSS 参考素材上传与 DashScope 异步 HTTP API 轮询；
   - `volc_ark`（火山方舟 Ark v3）：统一管理 `ARK_API_KEY` 鉴权、本地图音 `data:` 编码与异步任务提交/轮询；
   - `openai`（OpenAI CLI）：统一管理图像生成与参考图编辑；
   - `command`（外部自定义插件）：统一管理用户 `providers.json` 注册的 `stdin/stdout` JSON 进程与异步 `collect` 协议；
   - `agent`（宿主委托）：不强绑外部 API，按结构化契约交由宿主 Agent 完成并回写证据。
3. **Model Profile 层（纯声明式模型规格层：`viral_video/adapters/models/catalog.py`）**
   纯数据目录（零 I/O、零子进程），声明每个模型所属 `provider`、`transport`、支持模态、时长区间、画幅、分辨率及特性集合（如 `first_frame`、`audio_ref`、`multi_voice`、`video_ref`、`negative_prompt`）。同时支持 **`provider:model` 显式限定名**（如 `bailian:wan27`、`bailian:happywan`、`bailian:cosyvoice`、`bailian:qwen_tts`、`volc_ark:seedance2`、`openai:image`）与简写别名（`wan27`、`happywan`、`seedance2`、`cosyvoice`、`qwen_tts`、`omni`、`qwen`、`bailian_image`、`openai`）。

## 选型原则与凭证安全

在用户明确约束内，先匹配输入模态、宽高比、时长和连续性需求，再按已验证的质量、价格和时延选择模型。无报价不虚构，未获授权不上传。`check` 是本地就绪态探测，`ready` 不保证远程账号权限或模型额度。按镜头需求规划，不因某模型缺少能力而静默删除创作条件；若模型不可用，优先考虑有授权的真实素材、照片动效或已登记的其他模型，不要盲目轮询多个付费服务。

不要把密钥写入计划、命令参数、报告或仓库。Provider 从进程环境读取密钥（`bailian` HTTP 读 `DASHSCOPE_API_KEY` 或 `BAILIAN_API_KEY`；`volc_ark` 读 `ARK_API_KEY` 或 `VOLCENGINE_API_KEY`），可信工作目录可使用 `.env`。

内置视频模型画像：
- `bailian:happywan`（简写 `happywan` / `bl` / `happyhorse`）：走 `bailian` Provider 的 `bl_cli` 通道，支持图像、本地视频与多音色参考（`2–45s`；`seed` 与 `negative_prompt` 置 `null`）。
- `bailian:wan27`（简写 `wan27` / `wan`）：走 `bailian` Provider 的 `dashscope_http` 通道并用 `bl` 上传本地参考素材，支持精确 `first_frame` 首帧续接与 `negative_prompt`（`2–15s`）。
- `volc_ark:seedance2`（简写 `seedance2` / `seedance`）：走 `volc_ark` Provider 的 `ark_http` 通道，本地图片与音频自动编码直传，视频参考需已授权远程地址（`2–15s`）。

多模态服务默认路由：图像生成与编辑默认 `openai`（可选 `bailian:image` / `bailian_image`）；语音合成默认 `bailian:cosyvoice`（当 `VIRAL_NARRATOR_TTS_MODEL` 以 `qwen` 开头时自动切 `bailian:qwen_tts`）；逐镜审片可选 `bailian:omni`，连续性检查可选 `bailian:qwen`，未配置时均交由 `agent` 宿主执行。

`E/production_plan.json` 示例（按实际镜头需求删改）：

```json
{"routes":{"S01-001":"real_video","S01-002":"video"},"video":"auto","models":{"S01-002":"volc_ark:seedance2"},"kinds":{"S01-002":"r2v"},"requirements":{"S01-002":["audio_ref"]},"services":{"image":"openai","edit":"openai","speech":"bailian:cosyvoice","review":"agent","continuity":"agent"}}
```

模型解析优先级：单镜 `models[shot_id]` > 项目 `video` > 用户 `providers.json` 的 `defaults.video` > `auto`（按优先级选取第一个满足全部 `features`/画幅/时长能力过滤的模型画像）。默认 `r2v` 自动挂载已确认的静态分镜与三库参考图；显式 `i2v` 取首图；`t2v` 仅用文本提示词。使用 `estimate` 或 `render --dry-run` 确认路由模型和 `plan_id` 后再执行 `render`。更换单镜模型可执行 `select S01-002 volc_ark:seedance2`，`compile` 后对目标镜头执行 `render --shot S01-002 --retry`。

统一服务调用契约：
- `run image request.json`：`{"directory":"/abs/dir","name":"prefix","prompt":"...","size":"9:16","model":"..."}`
- `run edit request.json`：在 `image` 基础上增加 `"images":["/abs/ref1.png"]`
- `run speech request.json`：`{"text":"...","voice":"...","rate":1.15,"output":"/abs/out.wav","model":"..."}`
- `run text|continuity|search|music|sound|asr request.json`：按服务契约调用已注册模型或返回 `delegate: "agent"` 由宿主处理。
- 正式生产 `run` 受当前活跃工作流阶段门禁保护；独立试音或画风试验请使用 `preview <service> request.json`。

## 注册自定义外部模型插件（Command Provider）

仅在可信用户配置目录（`VIRAL_CONFIG_DIR` / `$XDG_CONFIG_HOME/viral-video` / `~/.config/viral-video/`）下的 `providers.json` 或 `VIRAL_PROVIDERS_FILE` 中注册绝对路径可执行程序：

```json
{"defaults":{"review":"agent"},"priority":{"video":["studio","happywan"]},"adapters":{"studio":{"command":["/absolute/path/to/adapter"],"capabilities":["video"],"kinds":["r2v"],"features":["audio_ref"],"seconds":[3,10],"ratios":["9:16"],"resolutions":["720P"],"timeout":900}}}
```

外部插件由 `CommandProvider` 统一托管：`stdin` 接收 `{"stage":"...","request":{...}}`，`stdout` 输出单个 JSON 对象，非零退出码代表失败。异步视频插件声明 `"async": true` 并同时提供 `video`（仅提交一次并返回 `task_id`）与 `collect`（按 `task_id` 下载结果至 `out_path`）能力；中断后通过 `recover 镜头ID` 安全取回原任务，严禁重投扣费。

## 冻结计划与账本对账

`execution_plan.json` 仅保存执行摘要；完整冻结请求（含具体 `model_id`、模型与 Provider 修订哈希、参考素材 SHA-256 与最终结构化提示词）、提交预算计数及远程 `task_id` 均持久化在项目本地 `production.db` 中。更换模型、环境变量模型名、参考素材或分镜后旧 `plan_id` 自动失效，须重新 `estimate` 核对后再渲染。
