# 模型架构：Adapter → Provider → Model 三层解耦与自主选型

服务配置只指定路由。连续性复核、渲染附带审片、混剪补配音和外部修复建议均须按[架构与控制权](architecture.md)显式委托。审片失败后由 Agent 决定下一步，不自动撤销指定模型重试。

模型执行子系统采用严格自上而下的三层树状结构，同层模块零互调：

1. **Modality Adapter 层（模态契约适配层：`viral_video/adapters/{router,video,multimodal,review}.py`）**
   面向顶层应用编排暴露单一门面，按输入输出模态（`video` / `multimodal` / `review`）统一完成参数校验、调用前文件快照与调用后物理媒体核验、多角色声线裁剪、六维审片量表与一票否决解析。
2. **Provider Transport 层（厂商通信底座：`viral_video/adapters/providers/`）**
   收敛各厂商平台的鉴权、文件上传、传输通道（标准库 HTTP / 四大厂商原生 CLI / 外部进程）、**实时 CLI 模型目录探测（`discover_models`）**与统一脱敏调用日志 `episode-NNN/logs/model_calls.jsonl`：
   - `bailian`（阿里云百炼 / DashScope）：统一管理 `bl` CLI 调用（视频 `happywan` / `wan3.0-video`、图像生成与多图参考编辑 `qwen-image-3.5` 且默认关闭水印 `--watermark false`、语音合成 `qwen-audio-4-tts` / `cosyvoice-v3.5-plus`、语音识别 `qwen-audio-3.1-asr-flash`、多模态审片 `qwen3.8-omni-flash`、文本 `qwen4-max`）、OSS 参考素材上传、DashScope 异步 HTTP API 轮询及 `bl model list --capability` 实时模型发现；
   - `volc_ark`（火山方舟 Ark）：同时支持 **`arkcli` CLI 通道（`ark_cli`）**与 **`ARK_API_KEY` 直连异步 HTTP 通道（`ark_http`）**；`arkcli` 通道覆盖旗舰/极速视频（`+gen --modality video` + `gen get` 轮询，本地视频自动走 TOS 上传）、图片生成与参考编辑（`+gen --modality image`）、语音合成（`+gen --modality audio`）、多模态六维审片与文本/联网检索（`+chat`），并支持 `arkcli models search --modality` 实时发现；
   - `minimax`（MiniMax）：统一管理 **`mmx` CLI 通道（`mmx_cli`）**，覆盖 `MiniMax-H3` V2 多参考视频与 `MiniMax-Hailuo-2.3` V1 视频、图像生成与 1–16 张参考图编辑（`MiniMax-H3-Image`）、语音合成（`speech-2.8-hd`）、语音转写（`asr-1.0`）、文本对话（`MiniMax-M4`）与联网搜索；
   - `openai`（OpenAI CLI）：统一管理 `openai images generate`/`edit`、`openai responses create`（创意策划/剧情/剧本/分镜/连续性文本生成，支持 `gpt-6.3-astra` / `gpt-6.2-sol`）以及 `openai images models --all` / `openai models list` 实时模型发现；
   - `command`（外部自定义插件）：统一管理用户 `providers.json` 注册的 `stdin/stdout` JSON 进程与异步 `collect` 协议；
   - `agent`（宿主委托）：不强绑外部 API，按结构化契约交由宿主 Agent 完成并回写证据。
3. **Model Profile 层（纯声明式模型规格与证据校验层：`viral_video/adapters/models/{catalog,evidence}.py`，零磁盘 I/O）**
   `catalog.py` 作为单一事实源声明接口、候选版本、参考容量限额（`ModelLimits`）与参考单价；`config/models/evidence.json` 仅补充实证效果证据及官方出处，由 `router.py` 在边界按 `config/models/capability_schema.json` 强校验加载。见[选模流程](models/selection.md)和[逐项核查表](models/catalog.md)。

## 厂商默认模型与候选表

候选名称用于发现与比较，不承诺实时可用或已完成样片验证。CLI 默认型号以实际请求与返回为准，动态覆盖后重新查询。

| 厂商 (`provider`) | 模态 / 能力 | 画像限定名（简写别名） | 默认主力版本 (`default_model`) | 目录候选版本 (`candidates`) | 通道与关键特性 |
|---|---|---|---|---|---|
| **阿里云百炼 (`bailian`)** | 视频生成（长镜多参考） | `bailian:happywan` (`happywan` / `bl`) | `happywan` | `happywan`, `happywan-prime` | `bl_cli`；`2–45s`，`480P`–`1080P`，支持首尾帧、多图/本地视频/远程素材/多音色、视频编辑与延长（`seed` 与 `negative_prompt` 置 `null`） |
| **阿里云百炼 (`bailian`)** | 视频生成（4K 优速版） | `bailian:happywan_prime` (`happywan-prime`) | `happywan-prime` | `happywan-prime`, `happywan` | `bl_cli`；`2–45s`，支持原生 `4K`（SDR/HDR）与更高速推理 |
| **阿里云百炼 (`bailian`)** | 视频生成（万相 3.0） | `bailian:wan30` (`wan30` / `wan3`) | `wan3.0-video` | `wan3.0-video`, `wan3.0-video-prime` | `bl_cli`；`2–30s`，支持首尾帧、`negative_prompt`、本地/远程多模态参考、视频编辑与延长 |
| **阿里云百炼 (`bailian`)** | 视频生成（HTTP 首帧） | `bailian:wan27` (`wan27` / `wan`) | 按 `kind` 映射 | `wan2.7-r2v`, `wan2.7-i2v-2026-04-25` | `dashscope_http` + `bl` 上传；`2–15s`，支持精确 `first_frame`、`remote` 与 `negative_prompt` |
| **阿里云百炼 (`bailian`)** | 图像生成与编辑 | `bailian:image` / `bailian:edit` | `qwen-image-3.5` | `qwen-image-3.5`, `qwen-image-3.0` | `bl_cli`；生图与多图 `edit` 一体化（上限 10 张参考图、支持高一致性多轮编辑与 RGBA），自动传 `--watermark false` |
| **阿里云百炼 (`bailian`)** | 语音合成（Qwen Audio 4） | `bailian:tts` (`bailian_tts`) | `qwen-audio-4-tts` | `qwen-audio-4-tts`, `qwen-audio-3.1-tts-flash` | `bl_cli`；内置默认语音路由，默认系统音色 `longanlingxin_v4`（切 3.1 自动匹配 `longanlingxin_v3.1`），支持方言与 `--instruction` |
| **阿里云百炼 (`bailian`)** | 语音合成（CosyVoice 3.5） | `bailian:cosyvoice` (`cosyvoice`) | `cosyvoice-v3.5-plus` | `cosyvoice-v3.5-plus`, `cosyvoice-v3.5-flash` | `bl_cli`；高表现力声音复刻与声音设计（v3.5 需传复刻/设计音色 ID；旧系统音色 `longanyang` 显式传 `cosyvoice-v3-flash`） |
| **阿里云百炼 (`bailian`)** | 语音合成（HTTP） | `bailian:qwen_tts` (`qwen_tts`) | `qwen3-tts-flash` | `qwen3-tts-flash`, `qwen-tts-flash` | `dashscope_http`；`VIRAL_NARRATOR_TTS_MODEL=qwen3*` 时启用 |
| **阿里云百炼 (`bailian`)** | 语音转写（ASR） | `bailian:asr` (`bailian_asr`) | `qwen-audio-3.1-asr-flash` | `qwen-audio-3.1-asr-flash`, `fun-asr` | `bl_cli`（`bl speech recognize`） |
| **阿里云百炼 (`bailian`)** | 六维多模态审片 | `bailian:omni` (`omni`) | `qwen3.8-omni-flash` | `qwen3.8-omni-flash`, `qwen3.5-omni-flash` | `bl_cli`（`bl omni --text-only`） |
| **阿里云百炼 (`bailian`)** | 创意 / 剧本 / 文本 / 连续性 | `bailian:qwen` (`qwen` / `bailian:text` / `bailian:script`) | `qwen4-max` | `qwen4-max`, `qwen3.8-max` | `bl_cli`（`bl text chat`，支持 `--system` / `--max-tokens` / `--temperature`） |
| **火山方舟 (`volc_ark`)** | 视频生成（Seedance 2.6 旗舰） | `arkcli:video` (`seedance26` / `seedance2.6` / `arkcli`) | `doubao-seedance-2-6-261215` | `doubao-seedance-2-6-261215`, `doubao-seedance-2-5-260628` | `ark_cli`；`4–30s`，支持 `480P`–`4K`、首尾帧（自动适配 `ratio=adaptive`）、单独音频驱动（`audio_only_ref`）、本地视频 TOS 自动上传、视频编辑/延长与 `draft` 480p 样片 |
| **火山方舟 (`volc_ark`)** | 视频生成（Seedance 2.6 Flash） | `arkcli:video_fast` (`seedance26_fast` / `seedance2.6-flash`) | `doubao-seedance-2-6-flash-261215` | `doubao-seedance-2-6-flash-261215`, `doubao-seedance-2-5-flash-261115` | `ark_cli`；`4–30s`，支持 `480P`–`1080P`（无 `4K` / `draft`），高性价比快速成镜 |
| **火山方舟 (`volc_ark`)** | 视频生成（Seedance 2.5 标准） | `arkcli:seedance25` (`seedance25` / `seedance2.5`) | `doubao-seedance-2-5-260628` | `doubao-seedance-2-5-260628`, `doubao-seedance-2-6-261215` | `ark_cli`；`4–30s`，支持 `480P`–`4K`、全模态参考/编辑/延长（`omni_reference_task_type`）与 `draft` 样片模式 |
| **火山方舟 (`volc_ark`)** | 视频生成（Seedance 2.5 Flash） | `arkcli:seedance25_fast` (`seedance25_fast` / `seedance2.5-flash`) | `doubao-seedance-2-5-flash-261115` | `doubao-seedance-2-5-flash-261115`, `doubao-seedance-2-0-fast-260128` | `ark_cli`；`4–30s`，**严格限制 `480P` / `720P`**（官方不支持 `1080P` 与 `4K`） |
| **火山方舟 (`volc_ark`)** | 视频生成（HTTP 直连） | `volc_ark:seedance2` (`seedance2` / `seedance`) | `doubao-seedance-2-6-261215` | `doubao-seedance-2-6-261215`, `doubao-seedance-2-5-260628` | `ark_http`；`4–30s`，`480P`–`4K`，本地图/音编码直传，视频参考需已授权远程 URL |
| **火山方舟 (`volc_ark`)** | 图像生成与编辑 | `arkcli:image` / `arkcli:edit` | `doubao-seedream-5-5-261028` | `doubao-seedream-5-5-261028`, `doubao-seedream-5-0-pro-260628` | `ark_cli`；支持 `9:16` 高清生图（`1440x2560`）与多图编辑，默认传 `--watermark=false` 去水印 |
| **火山方舟 (`volc_ark`)** | 语音与音频合成 | `arkcli:speech` (`arkcli:tts`) | `doubao-seed-tts-2.0` | `doubao-seed-tts-2.0`, `doubao-seed-audio-1-5-261128` | `ark_cli`；注：`arkcli +gen` 当前契约仅接管 `tts-2.0` 与 `seed-audio-1-5`，勿传 `doubao-seed-tts-3-0` |
| **火山方舟 (`volc_ark`)** | 创意 / 剧本 / 审片 / 检索 | `arkcli:review` / `arkcli:chat` (`volc_ark:script`) | `doubao-seed-2-2-turbo-261215` | `doubao-seed-2-2-turbo-261215`, `doubao-seed-2-1-pro-260915` | `ark_cli`（`+chat`）；`2-2-turbo` 原生支持文/图/视频/音频四模态与 `--instructions` |
| **MiniMax (`minimax`)** | 视频生成（V2 多参考） | `mmx:h3` (`mmx` / `minimax:video`) | `MiniMax-H3` | `MiniMax-H3`, `MiniMax-Hailuo-2.3` | `mmx_cli`；`4–15s`，支持首尾帧、本地/远程图/视频/多音色（`720P`→`768P`，`1080P`→`2K`） |
| **MiniMax (`minimax`)** | 视频生成（V1 首帧） | `mmx:hailuo` (`hailuo`) | `MiniMax-Hailuo-2.3` | `MiniMax-Hailuo-2.3`, `MiniMax-Hailuo-2.3-Fast` | `mmx_cli`；`5–6s`，`720P`–`1080P`，专注 `t2v` 与 `i2v` 首帧生视频 |
| **MiniMax (`minimax`)** | 图像生成与编辑 | `mmx:image` / `mmx:edit` | `MiniMax-H3-Image` | `MiniMax-H3-Image`, `image-01` | `mmx_cli`；支持 `t2i` 与 1–16 张参考图一致性编辑 |
| **MiniMax (`minimax`)** | 语音合成（TTS） | `mmx:speech` (`mmx:tts`) | `speech-2.8-hd` | `speech-2.8-hd`, `speech-2.6-hd` | `mmx_cli`（`mmx speech synthesize`） |
| **MiniMax (`minimax`)** | 创意 / 剧本 / 文本 / 连续性 | `mmx:text` (`minimax:m4` / `mmx:script`) | `MiniMax-M4` | `MiniMax-M4`, `MiniMax-M3.1-Flash` | `mmx_cli`；`M4` 旗舰推理（1M 上下文），`M3.1-Flash` 高速低成本，支持 `--system` |
| **MiniMax (`minimax`)** | 语音转写 / 联网搜索 | `mmx:asr` / `mmx:search` | `asr-1.0` / CLI 内置 | `asr-1.0` | `mmx_cli`（`speech transcribe` / `search query`） |
| **OpenAI (`openai`)** | 创意 / 剧本 / 文本 / 连续性 | `openai:text` (`openai_text` / `openai:script` / `gpt-6.3-astra`) | `gpt-6.3-astra` | `gpt-6.3-astra`, `gpt-6.2-sol` | `openai_cli`（`openai responses create --instructions ... --format json`）；自动记录真实返回 `model` 与 token `usage`（含 `reasoning_tokens`） |
| **OpenAI (`openai`)** | 图像生成与编辑 | `openai:image` (`openai`) | CLI 默认值，未指定时未知 | `gpt-image-2.6-sunburst`, `gpt-image-2.5-sunburst` | `openai_cli`；记录指定型号或 cli-default、分辨率与参考图数，可通过 `VIRAL_OPENAI_IMAGE_MODEL` 或 `request.json` 的 `"model"` 指定（另有快速版 `gpt-image-2.6-flare`） |

## Agent 运行时模型发现与自主判断协议

Agent 在项目启动或需要选模/换模时，通过以下两级命令自主感知本机可用模型：

```bash
# 1. 零网络快速查看所有已就绪画像、默认版本与 候选 (candidates)
"$R" "$P" models

# 2. 按需实时调用本机厂商 CLI 查询远端/最新发布的模型目录
"$R" "$P" models --live
"$R" "$P" models --live --provider volc_ark --modality video --limit 6
```

**Agent 自主选型准则**：
1. **严格优先级（全模态统一，永不静默覆写全局配置）**：
   - **① 用户本次明确指定最高**：CLI `--provider`/`--model`（或 `request.json` 显式字段）> 环境变量（`VIRAL_CREATIVE_MODEL` / `VIRAL_SCRIPT_MODEL` / `VIRAL_STORYBOARD_MODEL` / `VIRAL_WRITING_MODEL` / `VIRAL_VIDEO_MODEL` / `VIRAL_IMAGE_MODEL` / `VIRAL_EDIT_MODEL` / `VIRAL_SPEECH_MODEL`）> 经过 `initialPrompt.md` 原话校验的 `user_overrides`（`{"stage": {"model": "...", "quote": "用户原话"}}`）。
   - **② 用户全局配置（`~/.config/viral-video/providers.json` 的 `defaults`）次之**：`check`、`models`、`resume` 会直接透出 `global_defaults` 与各阶段 `effective_routes`（含 `source`）。凡全局 `defaults` 已显式指定非 `"auto"` 的阶段，**严禁在 `E/production_plan.json` 中用普通 `services` 或 `video` 覆盖**（路由层会自动忽略冲突的项目配置并保留全局默认值，并在 `finish` 门禁中核查 `logs/model_calls.jsonl` 外部调用留痕，未调外部模型直接自写将判 `REWORK`）。
   - **③ 两者均未指定时，才走项目兜底 / 自动探测 / 内置默认**：仅当某阶段在提示词和全局配置中都未明确要求（或全局写 `"auto"`）时，才采用 `E/production_plan.json` 的兜底选型、自动能力探测或内置默认（`creative`/`script`/`storyboard` 默认 `agent`）。
2. **能力硬约束优先**（适用于未全局锁定或单镜特殊约束）：先匹配镜头的硬性特征——`>15s` 超长单镜选 `bailian:happywan`（`2–45s`）；需要首帧精确锁定的连续动作镜优先选带 `first_frame` 的 `arkcli:video`、`mmx:h3` 或 `bailian:wan27`；需要本地视频动作参考（`video_ref` + `local_video`）选 `bailian:happywan`、`bailian:wan30`、`arkcli:video` 或 `mmx:h3`。
3. **旗舰版 vs 极速版动态权衡**：成片高潮镜、特写表演镜与封面优先选用各模态旗舰第 1 候选（如 `doubao-seedance-2-6-261215`、`MiniMax-H3`、`happywan-prime`、`doubao-seedream-5-5-261028`）；预览试跑、过渡空镜或用户要求低成本/高速度时切至 Flash / 次选版本（如 `arkcli:video_fast`、`mmx:hailuo` 的 `MiniMax-Hailuo-2.3-Fast`、`MiniMax-M3.1-Flash`）。
4. **遇模型未开通/配额不足时自主平滑降级**：若某厂商默认主力版本返回 `ModelNotOpen`、权限受限或限流（不要盲目重复扣费重试），先在同一画像的 `candidates[1]`（上一代稳定版）或 `models --live` 返回的已开通型号间切换，通过环境变量（如 `VIRAL_OPENAI_TEXT_MODEL`、`VIRAL_TEXT_MODEL`、`VIRAL_ARKCLI_CHAT_MODEL`、`VIRAL_MMX_TEXT_MODEL`、`VIRAL_ARKCLI_VIDEO_MODEL`、`VIRAL_MMX_VIDEO_MODEL`、`VIRAL_BL_MODEL`）或 `request.json` 的 `"model"` 精确指定；单镜换模用 `select S01-002 arkcli:video_fast` 后重新 `compile` + `estimate`。

## 凭证安全、沙箱配置与费用遥测

不要把密钥写入计划、命令参数、报告或仓库。CLI 通道优先复用各厂商 CLI 已登录的本地凭证（`bl auth`、`openai`、`mmx auth`、`arkcli auth`）；HTTP 通道从进程环境读取密钥（`bailian` HTTP 读 `DASHSCOPE_API_KEY` 或 `BAILIAN_API_KEY`；`volc_ark` HTTP 读 `ARK_API_KEY` 或 `VOLCENGINE_API_KEY`），可信工作目录可使用 `.env`。

在沙箱受限环境无法直接读取 `~/.config/viral-video/providers.json` 时，支持两种无侵入方案：
1. 设置环境变量 `VIRAL_PROVIDERS_JSON='{"defaults":{"video":"bailian:happywan",...}}'` 内联传入配置；
2. 运行 `"$R" "$P" config sync-sandbox <工作区目录>` 将 `providers.json` / `preferences.json` 以 `0600` 权限同步到沙箱可访问目录，再导出 `VIRAL_CONFIG_DIR=<工作区目录>`（可用 `"$R" "$P" config show` 校验当前生效配置源）。

所有模型调用通过线程锁与 `fcntl.flock` 并发安全地写入 `episode-NNN/logs/model_calls.jsonl`（包含脱敏命令、耗时与真实 `usage` 用量：token 数、图像张数/尺寸、视频秒数/分辨率、TTS 字符数）。随时执行 `"$R" "$P" cost` 可按模型与阶段汇总实际调用耗时、用量与参考费用（同时写入 `production_report.json["cost_summary"]` 与 `fees`）。

`E/production_plan.json` 最小差异示例（**只写需要补充的路由、镜头特殊需求、或用户在提示词中明确点名的 `user_overrides`；不要把未修改的全局阶段重新填一遍**）：

```json
{"routes":{"S01-001":"real_video","S01-002":"video"},"kinds":{"S01-002":"r2v"},"requirements":{"S01-002":["audio_ref"]},"user_overrides":{"script":{"model":"bailian:qwen4-max","quote":"剧本用 qwen4-max"}}}
```

用户级 `~/.config/viral-video/providers.json` 的 `defaults` 用于持久指定本机各阶段默认模型（优先级高于 `E/production_plan.json` 的普通 `services`/`video`，仅可被本次用户提示词 `user_overrides`、环境变量或 CLI `--provider`/`--model` 覆盖）：

```json
{"defaults":{"creative":"openai:gpt-6.3-astra","script":"openai:gpt-6.3-astra","storyboard":"openai:gpt-6.3-astra","video":"bailian:happywan","image":"bailian:qwen-image-3.5","edit":"bailian:qwen-image-3.5","speech":"bailian:qwen-audio-4-tts"}}
```

创意与剧情类阶段解析优先级（**用户本次指定 > 全局配置 > 项目兜底 > 内置默认**）：单次 `--provider`/`--model`（或 `request.json` 的 `provider`/`model`）> 环境变量（`VIRAL_CREATIVE_MODEL` / `VIRAL_SCRIPT_MODEL` / `VIRAL_STORYBOARD_MODEL` / `VIRAL_WRITING_MODEL`）> 经 `initialPrompt.md` 校验的 `user_overrides[stage]` > 用户全局 `providers.json` 的 `defaults[stage|text]` > 项目 `E/production_plan.json` 的 `services[stage|text]` / `creative_plan.json` 的 `creative_models` > 内置默认 `agent`。

视频模型解析优先级：单镜显式 `select`（`models[shot_id]`）> 环境变量 `VIRAL_VIDEO_MODEL` / 经 `initialPrompt.md` 校验的 `user_overrides.video` > 用户全局 `providers.json` 的 `defaults.video` > 项目 `E/production_plan.json` 的 `video` > `auto`（按优先级选取第一个满足全部 `features`/画幅/时长能力过滤且本地 CLI/密钥已就绪的模型画像）。默认 `r2v` 自动挂载已确认的静态分镜与三库参考图；显式 `i2v` 取首图；`t2v` 仅用文本提示词。使用 `estimate` 或 `render --dry-run` 确认路由模型和 `plan_id` 后再执行 `render --plan-id ID`。更换单镜模型可执行 `select S01-002 arkcli:video`，重新 `compile` 并运行 `estimate --shot S01-002 --retry` 核对新 `plan_id` 后，再执行 `render --shot S01-002 --retry --plan-id ID`。

统一服务调用契约：
- `run creative|script|storyboard`（不带文件）：查看该阶段当前生效路由（`delegate: "agent"` 或 `delegate: "external"` 及目标 `provider`/`profile`/`model`/`candidates`）。
- `run creative|script|storyboard request.json [--provider SPEC] [--model ID]`：`{"prompt":"...","system":"可选系统指令","provider":"可选画像或厂商","model":"可选具体模型ID","max_tokens":4096,"output":"/可选保存绝对路径"}`（若当前路由为 `agent` 则返回 `delegate: "agent"`；为外部模型时执行调用并记录到 `model_calls.jsonl`）。
- `run image request.json`：`{"directory":"/abs/dir","name":"prefix","prompt":"...","size":"9:16","model":"..."}`
- `run edit request.json`：在 `image` 基础上增加 `"images":["/abs/ref1.png"]`
- `run speech request.json`：`{"text":"...","voice":"...","rate":1.15,"output":"/abs/out.wav","model":"..."}`
- `run text|continuity|search|music|sound|asr request.json [--provider SPEC] [--model ID]`：按服务契约调用已注册模型或返回 `delegate: "agent"` 由宿主处理。
- 正式生产 `run` 受当前活跃工作流阶段门禁保护；独立试音、剧情模型试跑或画风试验请使用 `preview <service> request.json [--provider SPEC] [--model ID]`。

## 注册自定义外部模型插件（Command Provider）

仅在可信用户配置目录（`VIRAL_CONFIG_DIR` / `$XDG_CONFIG_HOME/viral-video` / `~/.config/viral-video/`）下的 `providers.json` 或 `VIRAL_PROVIDERS_FILE` 中注册绝对路径可执行程序：

```json
{"defaults":{"review":"agent"},"priority":{"video":["studio","happywan"]},"adapters":{"studio":{"command":["/absolute/path/to/adapter"],"capabilities":["video"],"kinds":["r2v"],"features":["audio_ref"],"seconds":[3,10],"ratios":["9:16"],"resolutions":["720P"],"timeout":900}}}
```

外部插件由 `CommandProvider` 统一托管：`stdin` 接收 `{"stage":"...","request":{...}}`，`stdout` 输出单个 JSON 对象，非零退出码代表失败。异步视频插件声明 `"async": true` 并同时提供 `video`（仅提交一次并返回 `task_id`）与 `collect`（按 `task_id` 下载结果至 `out_path`）能力；中断后通过 `recover 镜头ID` 安全取回原任务，严禁重投扣费。

## 冻结计划与账本对账

`execution_plan.json` 仅保存执行摘要；完整冻结请求（含具体 `model_id`、模型与 Provider 修订哈希、参考素材 SHA-256 与最终结构化提示词）、提交预算计数及远程 `task_id` 均持久化在项目本地 `production.db` 中。更换模型、环境变量模型名、参考素材或分镜后旧 `plan_id` 自动失效，须重新 `estimate` 核对后再渲染。
