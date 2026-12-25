# 能力与模型选择

在用户明确约束内，先匹配输入模态、比例、时长和连续性，再按已验证的质量、价格和时延选择。无报价不虚构，未获授权不上传。check 是本地探测，ready 不保证远程权限或模型在线。按镜头规划，不因模型缺少能力静默删除条件。若模型不可用，优先考虑有授权的真实素材、照片动效或已登记的其他适配器。不要自动尝试多个付费服务。

不要把密钥写入计划、命令参数、报告或仓库。适配器读进程环境，旧项目可在可信工作目录使用 .env。内置 happywan 走 bl，wan27 走 DashScope API 并用 bl 上传素材，seedance2 走 Ark API。Wan 读取 DASHSCOPE_API_KEY 或 BAILIAN_API_KEY，Seedance 读取 ARK_API_KEY 或 VOLCENGINE_API_KEY。Seedance 本地图片和声音可直接传，视频参考需用户许可的远程地址。OpenAI CLI 提供 image 和 edit。语音默认 cosyvoice，也支持 qwen_tts，指定其他声音服务时沿用风格包的语速、表演和后期指导，忽略不适用的厂商命令。审核可选 omni，连贯性可选 qwen。未配置时两者由 Agent 审核。保留 image 和 bl 原生命令供明确使用对应工具的任务，日常优先 run 接口。

E/production_plan.json 示例，按实际镜头删改

```json
{"routes":{"S01-001":"real_video","S01-002":"video"},"video":"auto","models":{"S01-002":"seedance2"},"kinds":{"S01-002":"r2v"},"requirements":{"S01-002":["audio_ref"]},"services":{"image":"openai","edit":"openai","speech":"cosyvoice","review":"agent","continuity":"agent"}}
```

每镜 models 优先，其次项目 video、用户 defaults.video、auto。auto 按用户优先级选择第一个通过能力过滤的适配器，缺省按内置顺序。由 Agent 比较创作效果后在 models 中固定选择。静态分镜仍需审核，默认 r2v 使用通过的关键帧。显式 i2v 取首图，t2v 仅用提示词，不用于需锁定外观的镜头。必要的负向提示词写入 requirements 的 negative_prompt。使用 estimate 或 render --dry-run 确认目标和模型，再运行 render。改选时执行 select S01-002 seedance2 或修改目标镜头的 models，compile 后仅对目标镜头 render --shot ID --retry，连续组按 operations.md 处理。

run image request.json 接收 directory、name、prompt，按需传 size、model。run edit 同时提供 images 路径数组。run speech 接收 text、voice、rate、output。路径优先绝对路径。run text、continuity、search、music、sound、asr 采用能力适配器或宿主。未配置时由 Agent 使用获准的宿主工具或真实授权素材，不声称已执行缺失服务。

## 增加适配器

只在可信用户配置目录（`VIRAL_CONFIG_DIR` / `$XDG_CONFIG_HOME/viral-video` / `~/.config/viral-video/`）下的 `providers.json` 或环境变量 `VIRAL_PROVIDERS_FILE` 指向的配置中注册，勿执行来源不明的项目脚本。示意配置如下。

```json
{"defaults":{"review":"agent"},"priority":{"video":["studio","happywan"]},"adapters":{"studio":{"command":["/absolute/path/to/adapter"],"capabilities":["video"],"kinds":["r2v"],"features":["audio_ref"],"seconds":[3,10],"ratios":["9:16"],"resolutions":["720P"],"timeout":900}}}
```

适配器是非交互进程。stdin 接收 JSON 对象，包含 stage 和 request。stdout 只输出一个 JSON 对象，失败返回非零。video 收到 kind、prompt、media、voice、duration、out_path、extra，需轮询到完成并写入 out_path，返回 model、task_id、elapsed_s。审核返回 score（0–10）和 critique，可返回 REJECT。文本返回 text。图片按 directory/name 写图，语音写 output。自定义适配器必须自行持久化未完成的异步 ID，调用超时后优先对账。不要在项目或日志保存访问令牌。

## 3.0 执行与恢复

同步视频进程写入 request.out_path 并返回 JSON。异步进程声明 "async":true，capabilities 至少含 video 和 collect。video 只提交一次并返回 task_id，collect 按 request.task_id 将原结果下载至 request.out_path。失败退出后用 recover 镜头ID 重新获取，审核前不进入成片。需要私有连接配置的任务请用原厂工具核对。未声明的自定义画幅、分辨率和时长能力在 providers 的 unverified 中列出，先确认兼容性。

execution_plan.json 只含摘要。完整冻结请求（含实际 `model_id`、适配器修订、媒体哈希与提示词）、计数和任务编号保存在项目本地 production.db。请保护项目目录，避免上传带临时授权链接的数据库、日志与媒体。默认 estimate 耗时按成片秒数的 1.5 倍粗估，费用未知。更换模型、环境变量指定的具体模型 ID、素材或分镜后重新预估，旧 `plan_id` 自动失效。正式生产调用 `run image|edit|speech|music|sound` 受阶段门禁约束，独立试验请显式使用 `preview <service>`。
