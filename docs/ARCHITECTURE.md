# `viral-video` 4.0 系统架构全景图

> **适用版本**：`viral-video 4.0.8`（`COMPILER_VERSION = "storyboard-4.0"`，`SCHEMA_VERSION = 400`）\
> **架构定位**：零第三方 Python 依赖（仅标准库 + Pillow）、严格五层单向树状分层、支持多 Agent 原生插件分发与离线全链路审片的端到端短视频生产引擎。

---

## 1. 系统上下文与多端分发架构（System Context & Distribution）

本视图展示 `viral-video` 如何以**单一源码真源**（`plugins/viral-video/skills/viral-video`）向多个 AI Agent 客户端分发，并在安装前统一完成依赖与 CLI 预检，在运行时通过唯一公共入口 `scripts/viral` 驱动本地工具与外部模型服务。

```mermaid
flowchart LR
    subgraph Clients["AI Agent 宿主生态"]
        AGY["Antigravity (agy)"]
        CLAUDE["Claude Code (claude)"]
        CODEX["Codex (codex)"]
        CURSOR["Cursor"]
        GEMINI["Gemini CLI"]
    end

    subgraph Dist["分发、预检与生命周期工具层 (tools/)"]
        PKG["package.py - 四端清单同步与 ZIP 打包"]
        NATIVE["marketplace.sh / native.py - 原生插件安装与纯插件升级"]
        MANAGE["install.sh / manage.py - 依赖预检、自动补装与目录安装"]
        MANIFESTS["四套原生插件清单 (.antigravity / .claude / .codex / .cursor)"]
    end

    subgraph Core["viral-video 4.0 运行时 (唯一入口 scripts/viral)"]
        SKILL["SKILL.md + 6 个模式包 (modes/*/MODE.md, CAMERA.md, workflow.json, quality.json) + 风格包 (styles/) + 工艺与摄影规范 (references/craft/camera/)"]
        KERNEL["viral_video 五层单向树内核"]
    end

    subgraph External["外部模型与本地工具底座"]
        BAILIAN["阿里云百炼 (bl CLI + DashScope HTTP)"]
        ARK["火山引擎方舟 (arkcli CLI + Ark v3 HTTP)"]
        MINIMAX["MiniMax (mmx CLI: H3 / Hailuo / Speech / Image)"]
        OPENAI["OpenAI CLI (images generate/edit + responses create)"]
        CUSTOM["外部自定义插件 (providers.json Command)"]
        LOCAL_TOOLS["FFmpeg/FFprobe (libass) · Pillow · Node 22+ / Chrome"]
    end

    subgraph Outputs["项目账本与交付物"]
        DB["production.db (SQLite 400) + model_calls.jsonl"]
        MEDIA["final.mp4 + final_clean.mp4 + cover.png + 字幕/文案"]
        VIEWER["单文件离线审片页 viewer.html (内置 marked.min.js)"]
    end

    PKG --> MANIFESTS
    MANIFESTS --> NATIVE
    NATIVE -- "install 前置预检" --> MANAGE
    NATIVE --> AGY
    NATIVE --> CLAUDE
    NATIVE --> CODEX
    MANAGE --> CURSOR
    MANAGE --> GEMINI

    Clients --> SKILL
    SKILL --> KERNEL
    KERNEL --> BAILIAN
    KERNEL --> ARK
    KERNEL --> MINIMAX
    KERNEL --> OPENAI
    KERNEL --> CUSTOM
    KERNEL --> LOCAL_TOOLS
    KERNEL --> DB
    KERNEL --> MEDIA
    KERNEL --> VIEWER
```

### 关键架构决策
- **单一源码真源**：核心逻辑与提示词规范仅存在于 [`plugins/viral-video/skills/viral-video`](../plugins/viral-video/skills/viral-video)，由 [`tools/package.py`](../tools/package.py) 强制校验 `version.py` 与四端 `plugin.json` 版本一致。
- **安装强预检、升级零侵入**：`install` 阶段强制检查 `git`、`ffmpeg/ffprobe (libass)`、`Pillow` 及常用模型 CLI，缺依赖优先自动补装，必需项未就绪则中止安装；`upgrade` 与 macOS LaunchAgent 定时更新严格保持**纯插件同步**，不触碰系统包管理器或用户配置。

---

## 2. 严格五层单向树状架构（Strict 5-Tier Unidirectional Tree）

`viral_video` 内核采用严格的五层单向依赖树，所有边界均由 [`tests/architecture.py`](../tests/architecture.py) 通过 **AST 静态分析 + DFS 环检测**自动守护。

```mermaid
flowchart TD
    subgraph T0["Tier 0 · 公共入口根 (cli)"]
        CLI["cli.py - 唯一 CLI 根, 绑定 ProductionContext, 加载 .env"]
    end

    subgraph T1["Tier 1 · 应用命令层 (application)"]
        ORCH["orchestrator.py - 顶层命令分发与里程碑 viewer 刷新"]
        PROD["production.py - 编译/渲染状态机/审片/恢复/合成调度"]
        WF["workflow.py - DAG 阶段调度与门禁凭据协调"]
        COMP["compiler.py - 批量编译并冻结 plan_id 与 model_id"]
        EXEC["executor.py - 独立镜头链并发调度器"]
        WORK["worker.py - 隔离渲染子进程 (__main__ 入口 #2)"]
    end

    subgraph T2["Tier 2 · 四大平行领域子系统 (同层零互调)"]
        subgraph T2A["creation · 创作与脚手架"]
            CR["scaffold.py · storyboard.py · assets.py · prompts.py"]
        end
        subgraph T2B["quality · 质量门禁引擎"]
            QL["inspection.py · approval.py · asset_check.py · verify.py"]
        end
        subgraph T2C["media · 本地视听后期"]
            MD["engine.py · media_prep.py · kenburns.py · stitch.py · timeline.py · subtitle_designer.py · deliver.py · bgm.py · ffmpeg_helpers.py · primitives.py"]
        end
        subgraph T2D["presentation · 离线审片展示"]
            PR["viewer.py + vendor/marked.min.js"]
        end
    end

    subgraph T3["Tier 3 · 基础设施与外部适配层 (同层零互调)"]
        AD["adapters/ - 唯一门面 router.py (Adapter -> Provider -> Model)"]
        ST["storage/ - database.py · ledger.py · registry.py · sync_store.py"]
        PB["probing/ - media.py (FFprobe/Pillow 无状态媒体核验)"]
    end

    subgraph T4["Tier 4 · 纯净内核与契约叶层 (零向上依赖)"]
        DM["domain/ - plan.py · style.py · storyboard.py · render_graph.py · sync.py"]
        PT["ports/ - contracts.py (ServiceRequest / VideoProvider / RemoteTask)"]
        CO["core/ - context.py · settings.py · env.py · version.py"]
    end

    CLI --> ORCH
    ORCH --> PROD
    ORCH --> WF
    PROD --> COMP
    PROD --> EXEC
    EXEC -. "子进程隔离" .-> WORK

    T1 --> T2A
    T1 --> T2B
    T1 --> T2C
    T1 --> T2D
    T1 --> AD
    T1 --> ST
    T1 --> PB

    T2A --> DM
    T2A --> CO
    T2B --> ST
    T2B --> PB
    T2B --> DM
    T2B --> CO
    T2C --> ST
    T2C --> PB
    T2C --> DM
    T2C --> CO
    T2D --> CO

    AD --> PB
    AD --> PT
    AD --> CO
    ST --> PB
    ST --> DM
    ST --> CO
    PB --> PT
    PB --> CO
    DM --> CO
```

### 静态守护的架构不变量（Architecture Invariants）

| 规则类别 | 约束内容 | 验证手段 |
|---|---|---|
| **单向树边界** | 严格遵循 `ALLOWED_PACKAGE_DEPS` 邻接矩阵，严禁跨层逆向引用与循环导入 | AST 导入图 + DFS 三色环检测 |
| **同层零耦合** | `application.production` ⊥ `application.workflow`；`media/` 下 6 个后期算子（`media_prep`/`kenburns`/`stitch`/`timeline`/`subtitle_designer`/`deliver`）两两零互调；`quality/` 叶子模块互不引用 | 模块级边集合校验 |
| **门面封装** | `adapters` 之外的上层模块只能通过 `viral_video.adapters` 根门面调用，禁止穿透引用子模块 | 静态导入前缀扫描 |
| **进程与依赖收敛** | 仅允许 `cli.py` 与 `worker.py` 两个 `__main__` 入口；禁止 `os.exec*` 与递归回跳调用 `scripts/viral`；零第三方 pip 依赖（仅标准库 + `PIL`） | 全包 AST 扫描 + 洁净环境导入测试 |

---

## 3. 分形三层模型适配子系统（Adapter → Provider → Model）

`viral_video/adapters/` 内部采用与外层同构的**分形三层解耦**，使新增模型只需在声明式目录加配置，新增厂商只需实现 `ProviderTransport` 协议，均不影响上层业务编排。

```mermaid
flowchart TD
    UPPER["Tier 1 Application (orchestrator / production / compiler / worker)"]
    FACADE["adapters/__init__.py + router.py (能力路由、解析、冻结指纹、超时策略)"]

    subgraph S31["Sub-tier 3.1 · Modality Adapter (模态契约层, 同层零互调)"]
        V_AD["video.py - 多音色裁剪、视频解码核验、任务采集"]
        M_AD["multimodal.py - 请求契约校验、输出文件快照与物理核验"]
        R_AD["review.py - 六维审片量表拼装、一票否决解析"]
    end

    subgraph S32["Sub-tier 3.2 · Provider Transport (厂商通信底座, 同层零互调)"]
        REG["providers/registry.py - Provider 注册表与本地就绪态探测"]
        BASE["providers/base.py (ProviderTransport + CLI 定位器) · http.py · telemetry.py"]
        P_BL["bailian.py (bl CLI + OSS 上传 + DashScope 异步 HTTP)"]
        P_ARK["volc_ark.py (arkcli CLI + Ark v3 异步 HTTP)"]
        P_MMX["minimax.py (mmx CLI: H3 / Hailuo / Image / Speech / ASR / Chat)"]
        P_OAI["openai.py (OpenAI CLI images + responses create)"]
        P_CMD["command.py (providers.json 外部 stdin/stdout JSON 插件)"]
        P_AGT["agent.py (宿主 Agent 委派协议)"]
    end

    subgraph S33["Sub-tier 3.3 · Declarative Model Profile (纯数据叶层, 零 I/O 零网络)"]
        CAT["models/catalog.py + evidence.py - ModelProfile/ModelLimits 单一规格真源、别名解析与纯内存证据校验"]
    end

    UPPER --> FACADE
    FACADE --> V_AD
    FACADE --> M_AD
    FACADE --> R_AD

    V_AD --> REG
    M_AD --> REG
    R_AD --> REG

    REG --> P_BL
    REG --> P_ARK
    REG --> P_MMX
    REG --> P_OAI
    REG --> P_CMD
    REG --> P_AGT

    P_BL --> BASE
    P_ARK --> BASE
    P_MMX --> BASE
    P_OAI --> BASE
    P_CMD --> BASE
    P_AGT --> BASE

    FACADE --> CAT
    V_AD --> CAT
    M_AD --> CAT
    R_AD --> CAT
    REG --> CAT
    P_BL --> CAT
    P_ARK --> CAT
    P_MMX --> CAT
    P_OAI --> CAT
    P_CMD --> CAT
    P_AGT --> CAT
```

### 内置模型路由映射与实时 CLI 发现

[逐镜选模](../plugins/viral-video/skills/viral-video/references/models/selection.md)由 Agent 主导。[核查表](../plugins/viral-video/skills/viral-video/references/models/catalog.md)区分接口、资料依据和待验证效果。候选列表不是实时排名。

```mermaid
flowchart LR
    A[Agent 定义硬约束与偏好] --> B[编译器解析镜头和实际参考]
    B --> C[models audit / match]
    D[catalog.py 接口、限额与路由] --> C
    E[evidence.json 实证状态与出处] --> C
    C --> F{Agent 复核条件和风险}
    F -->|需调整| A
    F -->|选定| G[estimate 冻结请求]
    G --> H[Agent 授权 render]
    H --> I[审片与实际调用核对]
    I -->|返工由 Agent 决定| A
```

describe 和 compare 离线检查型号。audit 和 match 复用编译器与路由的硬条件检查，不生成、不执行外部模型。preferences 只用于比较。estimate 记录最近一批选型，历史调用以分集日志和账本为准。

| 能力阶段 | 默认路由 / 候选画像 | 候选版本示例 | 底层 Provider & 通道 | 关键能力约束 |
|---|---|---|---|---|
| **视频生成 (`video`)** | `bailian:happywan` (`2–45s`) / `bailian:happywan_prime` (`4K`) / `bailian:wan30` (`2–30s`) / `bailian:wan27` (`2–15s`) / `arkcli:video` (`seedance26`, `4–30s`, `4K`) / `arkcli:video_fast` (`seedance26_fast`, `1080P`) / `seedance25` (`4–30s`, `4K`) / `seedance25_fast` (`720P`) / `volc_ark:seedance2` / `mmx:h3` (`4–15s`, `2K`) / `mmx:hailuo` / 自定义 `command` | `happywan` & `happywan-prime` · `wan3.0-video` & `wan3.0-video-prime` · `doubao-seedance-2-6-261215` & `2-5-260628` · `MiniMax-H3` & `MiniMax-Hailuo-2.3` | `bl_cli` / `dashscope_http` / `ark_cli` / `ark_http` / `mmx_cli` / `subprocess` | 按 `features`（`first_frame`/`last_frame`/`audio_ref`/`audio_only_ref`/`video_ref`/`local_video`/`remote`/`video_edit`/`video_extend`/`draft`）、画幅、分辨率与时长区间自动过滤 |
| **图像生成与修图 (`image`/`edit`)** | 默认 `openai:image`（可选 `bailian:image` / `arkcli:image` / `mmx:image`） | `gpt-image-2.6-sunburst` & `2.5-sunburst` · `qwen-image-3.0` & `2.1-pro` · `doubao-seedream-5-5-261028` & `5-0-pro` · `MiniMax-H3-Image` & `image-01` | `openai_cli` / `bl_cli` / `ark_cli` / `mmx_cli` | 调用前后文件快照比对 + Pillow 物理图像校验（`bl` 默认强制 `--watermark false`） |
| **语音合成与转写 (`speech`/`asr`)** | 默认 `bailian:cosyvoice`（可选 `bailian:tts` / `bailian:qwen_tts` / `arkcli:speech` / `mmx:speech`；转写 `bailian:asr` / `mmx:asr`） | `cosyvoice-v3.5-flash` & `v3-flash` · `qwen-audio-3.1-tts-flash` & `3.0` · `doubao-seed-tts-2.0` & `seed-audio-1-5` · `speech-2.8-hd` & `2.6-hd` | `bl_cli` / `dashscope_http` / `ark_cli` / `mmx_cli` | `FFprobe` 物理音轨校验 + `speech-cache/` 复用 |
| **创意 / 剧本 / 分镜 / 文本 (`creative`/`script`/`storyboard`/`text`)** | 严格遵循：用户提示词（`user_overrides` 经 `initialPrompt.md` 校验）/ CLI / 环境变量 > 全局 `providers.json` > 项目兜底 > 默认 `agent` | `gpt-6.3-astra` & `gpt-6.2-sol` · `qwen4-max` & `qwen3.8-max` · `doubao-seed-2-2-turbo-261215` & `2-1-pro` · `MiniMax-M4` & `M3.1-Flash` | 宿主 Agent / `openai_cli` / `bl_cli` / `ark_cli` / `mmx_cli` | `check`/`models`/`resume` 透出 `effective_routes`；外部模型阶段由 `finish` 门禁强校验 `logs/model_calls.jsonl` 留痕 |
| **审片与连续性 (`review`/`continuity`)** | 默认 `agent`（可选 `bailian:omni` / `arkcli:review` / `openai:text` / `bailian:qwen` / `arkcli:chat` / `mmx:text`） | `qwen3.8-omni-flash` & `3.5-omni` · `gpt-6.3-astra` & `gpt-6.2-sol` · `qwen4-max` & `qwen3.8-max` · `doubao-seed-2-2-turbo-261215` & `2-1-pro` · `MiniMax-M4` & `M3.1-Flash` | 宿主 Agent / `openai_cli` / `bl_cli` / `ark_cli` / `mmx_cli` | 六维量表评分 + 单维 `<= 5` 分一票否决 |

---

## 4. 端到端生产流水线与质量门禁状态机（Pipeline & Quality Gates）

### 4.1 Agent 主导的生产流程

[架构与控制权](../plugins/viral-video/skills/viral-video/references/architecture.md) 是六种模式共用的执行规范。下图的箭头表示产物依赖。每次工具返回后，Agent 检查结果并决定下一步。

| Python 审计范围 | 控制边界 |
|---|---|
| application/orchestrator、workflow、quality/inspection | 单命令分发，批量验收先检查就绪集合，外部建议与裁决分离，禁止代写稿件或证据 |
| application/production、compiler、worker | 批次摘要绑定镜头、轮次和审片选项，技术回执与阶段验收分离，连续性服务和补配音须显式选择 |
| adapters/review、providers/{bailian,minimax,volc_ark,http} | 审片错误直接返回，只允许对已知的幂等轮询和下载操作进行有界传输重试 |
| 批次执行、媒体处理、存储与 viewer | 允许批内并发、帧接续、编码检查、原任务恢复、快照与审片页刷新，不触发下一阶段 |


6 个模式包（`drama` / `cinematic` / `commercial` / `documentary` / `educational` / `atmospheric`）通过各自的 `modes/<mode>/workflow.json` 声明分层 DAG，同层节点可并行推进，核心主干如下：

```mermaid
flowchart LR
    P0["1. 自主导演与调研: creative / research / facts"] --> P1["2. 剧本与三库资产: script / cast / movie-set / props / media_sources.json"]
    P1 --> P2["3. 分镜与编译: storyboard -> compile (三库校验)"]
    P2 --> P3["4. 静态预演锁定: animatic (--generate / --confirm)"]
    P3 --> P4["5. 混合镜头生产: estimate 确认计划后 AI 并发渲染 (executor -> worker) + 本地实材剪辑 (media / motion)"]
    P4 --> P5["6. 逐镜审片与恢复: judge / review / recover (全部 ACCEPT 放行)"]
    P5 --> P6["7. 混剪、时间轴与字幕: stitch -> timeline -> subtitle (ASS / Y2K HTML)"]
    P6 --> P7["8. 双版交付与总审: deliver -> verify -> audit (final.mp4 + final_clean.mp4)"]

    P2 -. "静默刷新" .-> VW["离线 viewer.html"]
    P3 -. "静默刷新" .-> VW
    P4 -. "静默刷新" .-> VW
    P5 -. "静默刷新" .-> VW
    P6 -. "静默刷新" .-> VW
    P7 -. "静默刷新" .-> VW
```

### 4.2 阶段验收门禁状态机（`finish` / `assess` / `checkpoint`）

每个阶段均受证据绑定门禁约束（拒绝 1 字节占位文件、跨阶段复用文件、敷衍占位证据及重复套话），并在前置动态文件集合增删时自动使旧凭据失效。为避免级联返工并压缩流程耗时，4.0 架构引入以下增强：
- **精准签名作用域与派生文件解耦**：`research`/`facts` 对 `creative_plan.json` 忽略延展叙事字段（`title`/`hook`/`emotional_arc` 等），对 `media_sources.json` 仅校验 `topic`/`verified_facts`/`real_media_not_applicable_reason`（追加 `sourcing_decisions`/`assets` 不触发失效）；`compile` 合并场景稿写入 `compiled_script.md` 而不覆写已定稿 `script.md`；修改 `subtitle_options` 不失效上游镜头；`delivery` 签名完全脱离 `cwd`。
- **批量提交与并发出图**：`checkpoint <batch.json>` 仅接收批次开始时已就绪的不同阶段，逐项检查证据。`storyboard animatic --generate --concurrency N` 与 `run/preview image-batch` 支持按 `depends_on` 分波并发出图与 `@<id>` 引用解析，底层 `telemetry.py` 通过线程锁 + `fcntl.flock` 保障 `model_calls.jsonl` 并发写入完整性。
- **配音/混音解耦与原生动态混音**：支持将 `audio_plan.json` 拆分为 `voice_plan.json`（`voice` 阶段）与 `mix_plan.json`（`sound` 阶段），修改 BGM/音效不失效 `voice` 凭据；`media/engine.py` 原生支持 `mute_shots`/`mute_windows`/`mute_fade_s`、`duck_on_speech`/`duck_shots`/`duck_gain`、`fade_in_s`/`fade_out_s` 与 EBU R128 `loudnorm`，无需手工拼接复杂 FFmpeg 命令。
- **真实用量遥测与费用汇总**：`openai responses create --format json` 捕获真实返回 `model` 与 token `usage`（含 `reasoning_tokens`），图像/视频/语音通道统一记录单位用量；`catalog.py` 纯数据声明参考单价，`scripts/viral <P> cost` 与 `production_report.json["cost_summary"]` 提供分模型/分阶段耗时与估算费用。

```mermaid
stateDiagram-v2
    [*] --> BLOCKED: 上游前置阶段未 DONE
    BLOCKED --> READY: 全部前置阶段 PASS 且指纹有效
    READY --> PENDING: 执行 finish STAGE FILE...
    READY --> PASS: finish STAGE --assess result.json 无新预警且证据合规
    READY --> ERROR: 开单校验异常 (不重置返工计数)
    PENDING --> PASS: assess 核验 PASS
    PENDING --> REWORK: assess 判定 REWORK 或占位/复用校验失败
    PENDING --> PENDING: 外部建议失败或尚未提交评估
    ERROR --> READY: 排障后重新提交
    REWORK --> READY: 仅返工受影响产物 (返工次数 <= 预算)
    REWORK --> ESCALATED: 超过最大返工预算 (停止无人值守重试)
    PASS --> READY: 上游关键输入变更导致签名失效
    PASS --> [*]
```

---

## 5. 持久化账本、并发安全与可移植设计（Storage & Concurrency）

```mermaid
flowchart TD
    subgraph ProjectRoot["项目根目录 projects/{project}/"]
        PLAN["creative_plan.json · media_sources.json · lore.md"]
        DB["production.db (SQLite 400 · PRAGMA trusted_schema=OFF · 0600 权限)"]
        LOCK["fcntl.flock 排他文件锁"]
        subgraph EP1["episode-001/ (按 episode 字段逻辑隔离)"]
            SRC["scenes/ · cast/ · movie-set/ · props/ · storyboard-panels/"]
            SNAP["只读投影快照: production_state.json · shots_state.json · shot_registry.json"]
            LOGS["logs/model_calls.jsonl (脱敏全量模型调用遥测)"]
            OUT["clips/ · final/ · delivery-vN/ · viewer.html"]
        end
        subgraph EP2["episode-002/ (独立分集空间)"]
            EP2_NOTE["共享根目录 production.db, 表级 episode 隔离"]
        end
    end

    subgraph Tables["production.db 核心表结构 (10 张表)"]
        T_SCH["工作流与审片: receipts · inspections"]
        T_REN["渲染状态机与防重投: jobs · tasks · counts · reservations"]
        T_ART["产物、状态与事件: state · artifacts · exports · events"]
    end

    DB --- Tables
    DB -- "@project 相对路径编解码" --> EP1
    DB -- "relocate 原子备份并重写路径" --> EP2
    LOCK --> DB
```

### 生产级稳定性保障机制
1. **并发隔离与单次提交保护**：`executor.py` 按镜头依赖链（`render_graph.py` 拓扑拆分）将互不依赖的镜头链并发派发到独立 `worker.py` 子进程；每镜每种输入指纹在 `counts` 表中严格限制最多 2 次提交预算；提交前落盘 `reservations`/`tasks`，中断后状态标记为 `UNRESOLVED`，优先走 `recover` 拉回原远端任务，防止重复扣费。
2. **账本唯一事实源**：`production_state.json`、`shots_state.json`、`shot_registry.json` 均为 `production.db` 的投影导出，删除后可通过 `status` 从 SQLite 完整回放重建。
3. **跨目录可移植性**：写入数据库的所有项目内路径均自动编码为 `@project/...` 相对标记；整目录移动后执行 `scripts/viral <P> relocate <旧绝对路径>` 即可原子备份并重绑定项目 JSON 清单路径。
4. **工作区与沙箱配置边界**：`core/settings.py` 强制禁止将项目目录指向技能目录或用户配置目录（`VIRAL_CONFIG_DIR` / `~/.config/viral-video`）；沙箱受限环境可通过 `VIRAL_PROVIDERS_JSON` 内联 JSON 或 `scripts/viral <P> config sync-sandbox <dest_dir>`（`0600` 权限同步）无侵入注入配置，同时保留配置文件不可读时的 fail-loud `PermissionError` 防护；密钥仅从环境变量或可信 `.env` 读取，写入 `model_calls.jsonl` 时由 `telemetry.py` 自动脱敏，绝不落盘至计划或仓库。
