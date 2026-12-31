# viral-video 4.0.10 系统架构

**用户给出选题与限制，宿主 Agent 负责导演和验收。** Agent 按主模式的依赖图选择工作，把一次检查或一个限定批次交给 `scripts/viral`。命令返回后，Agent 看画面、听声音、核对证据，决定继续、返工或停止。Python 不遍历就绪阶段，也不自行换模重投。

[打开离线工作流全景与子图](workflow.html) · [物理复核流程](workflow.html#physics) · [Skill 入口](../plugins/viral-video/skills/viral-video/SKILL.md) · [控制权约定](../plugins/viral-video/skills/viral-video/references/architecture.md) · [操作手册](../plugins/viral-video/skills/viral-video/references/operations.md)

## 从选题到双版成片

实线表示工作与产物依赖，虚线表示 Agent 根据结果选择的恢复路径。图中按制作目的分组，六种模式的实际门禁顺序见第 4 节。

```mermaid
flowchart TD
    U["选题、素材、预算、指定模型"] --> A{"Agent 判断入口"}
    A -->|新建| B["check / models → 初始化项目，保存原始要求"]
    A -->|续作| R["resume / status → 查失效项与原任务"]
    A -->|仅试跑| T["preview 指定服务 → 返回样片，可能计费"]
    B --> C["调研与三套创意比较 → 主模式、风格、规格"]
    C --> D["剧本或视听设计 → 资产、声音与分镜"]
    D --> E["编译场景 → 校验素材、帧接续、同步与物理计划 → 静帧预演"]
    E --> F{"Agent 逐镜选制作路径"}
    F -->|生成| G["models audit / match → estimate → 核对型号和预算"]
    G --> H["按 plan_id 提交，独立链并发、尾帧依赖串行"]
    F -->|实拍| I["截取视频、校验并登记"]
    F -->|照片| J["构图与运动处理、检查抖动并登记"]
    H --> K["验收 render → 逐镜审片、物理取证与正式音轨复核"]
    I --> K
    J --> K
    K --> L{"全部镜头 ACCEPT 且 review 通过？"}
    L -.->|仅证据过期，重新取证| K
    L -.->|内容、物理或同步缺陷| D
    G -.->|能力或预算不符| F
    H -.->|远程状态未知| R
    R -.->|先恢复原任务，再定位就绪阶段| A2["Agent 回到受影响节点"]
    L -->|通过| M["完成模式余项 → stitch 母版 → 时间轴与字幕"]
    M --> N{"quality 审核母版"}
    N -.->|混音或字幕问题| M
    N -->|通过| O["run delivery → 验证双版 → 验收 delivery"]
    O --> P{"audit.accepted 且实物齐全？"}
    P -->|是| Q["交付发行版、干净版、封面、文案与报告"]
    P -.->|否| R
```

**三张图解决三个问题。** 主模式的 `workflow.json` 决定阶段依赖，镜头的 `render_graph.py` 决定一个批次内部如何并发，第 2 节的模块图约束 Python 导入方向。返工由 Agent 发起，生产依赖图本身保持无环。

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
        SKILL["SKILL.md + 6 个模式包 (modes/*/MODE.md, CAMERA.md, AUDIO.md, workflow.json, quality.json) + 风格包 (styles/) + 工艺与摄影规范 (references/craft/camera/)"]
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

## 2. 五层模块依赖与调用边界

`viral_video` 内核采用五层有向无环依赖图，所有边界均由 [`tests/architecture.py`](../tests/architecture.py) 通过 **AST 静态分析 + DFS 环检测**自动守护。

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
            MD["engine.py · media_prep.py · kenburns.py · stitch.py · timeline.py · subtitle_designer.py · deliver.py · bgm.py · ffmpeg_helpers.py · primitives.py · physics_probe.py"]
        end
        subgraph T2D["presentation · 离线审片展示"]
            PR["viewer.py + vendor/marked.min.js"]
        end
    end

    subgraph T3["Tier 3 · 适配器与存储可依赖 probing"]
        AD["adapters/ - 唯一门面 router.py (Adapter -> Provider -> Model)"]
        ST["storage/ - database.py · ledger.py · registry.py · sync_store.py · physics_store.py"]
        PB["probing/ - media.py (FFprobe/Pillow 无状态媒体核验)"]
    end

    subgraph T4["Tier 4 · 领域、契约与基础配置"]
        DM["domain/ - plan.py · style.py · storyboard.py · render_graph.py · sync.py · physics.py"]
        PT["ports/ - contracts.py (ServiceRequest / VideoProvider / RemoteTask)"]
        CO["core/ - context.py · settings.py · env.py · version.py · physics_config.py"]
    end

    CLI --> ORCH
    CLI --> CO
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
| **模块依赖边界** | 严格遵循 `ALLOWED_PACKAGE_DEPS` 邻接矩阵，严禁跨层逆向引用与循环导入 | AST 导入图 + DFS 三色环检测 |
| **同层零耦合** | `application.production` ⊥ `application.workflow`；`media/` 下 7 个媒体算子（`media_prep`/`kenburns`/`stitch`/`timeline`/`subtitle_designer`/`deliver`/`physics_probe`）两两零互调；`quality/` 叶子模块互不引用 | 模块级边集合校验 |
| **门面封装** | `adapters` 之外的上层模块只能通过 `viral_video.adapters` 根门面调用，禁止穿透引用子模块 | 静态导入前缀扫描 |
| **进程与依赖收敛** | 仅允许 `cli.py` 与 `worker.py` 两个 `__main__` 入口；禁止 `os.exec*` 与递归回跳调用 `scripts/viral`；Python 仅使用标准库和 Pillow（`PIL`） | 全包 AST 扫描 + 洁净环境导入测试 |

---

## 3. 模型适配与逐镜选择（Adapter → Provider → Model）

`viral_video/adapters/` 按模态、厂商传输、型号声明分层。新增同协议型号需核对接口、限额、证据与测试。新增传输方式还需实现并注册厂商适配器。

```mermaid
flowchart TD
    UPPER["Tier 1 Application (orchestrator / production / compiler / worker)"]
    FACADE["adapters/__init__.py + router.py (能力路由、解析、冻结指纹、超时策略)"]

    subgraph S31["Sub-tier 3.1 · Modality Adapter (模态契约层, 同层零互调)"]
        V_AD["video.py - 多音频参考校验、视频解码核验、任务采集"]
        M_AD["multimodal.py - 请求契约校验、输出文件快照与文件核验"]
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

### 型号声明、候选审计与提交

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

| 环节 | 输入与实现 | Agent 检查什么 |
|---|---|---|
| 解析配置 | `check`、`models` 返回 `effective_routes`。明确指定优先，全局锁定优先于普通项目配置 | 核对原始要求与授权。创意、剧本、分镜如委托外部模型，保留 `run` 的调用记录 |
| 查询型号 | `models describe NAME`、`models compare A B`。接口和 `ModelLimits` 由 [catalog.py](../plugins/viral-video/skills/viral-video/viral_video/adapters/models/catalog.py) 定义 | 核对时长、画幅、首尾帧和素材组合。仅显式 `models --live` 查询远程目录 |
| 加载证据 | [router.py](../plugins/viral-video/skills/viral-video/viral_video/adapters/router.py) 读取并校验 [evidence.json](../plugins/viral-video/skills/viral-video/config/models/evidence.json)，模型层在内存中匹配配置、厂商、通道与 ID | 候选可复用同通道保守限额，不能继承主型号的效果结论。`benchmark: null` 表示没有项目基准 |
| 审计分镜 | `production_plan.json` 的 `requirements` 是硬条件，`preferences` 仅供比较。编译后用 `models audit` 检查全片，`models match --shot ID` 查看单镜 | 先查 `input_error`、`sync_error`，再看 `missing`、`runtime_missing`。候选不会改写已指定的模型，远程素材大小与时长可能未测 |
| 核对提交 | `estimate.decisions` 列出逐镜实际型号、通道、参考与费用。最近计划写入 `execution_plan.json` | 费用未知不能当作免费。显式 `auto` 按优先级筛选兼容实现。换模、改参数或重投要重新预估 |
| 检查实物 | `render --plan-id ID` 沿用预估筛选条件。若委托审片，两次均加 `--with-review` | 计划摘要防止参数漂移，授权来自用户。结合账本、`logs/model_calls.jsonl`、样片和实际用量核查 |

仅 `supported` 可满足相应任务硬条件。`conditional` 需验证，`unknown` 缺少依据，`unsupported` 表示当前路径无法满足。接口可接收多条声音不保证说话人绑定或精确口型。查询、审计和预估均不提交生成任务。

按需查阅[能力字段](../plugins/viral-video/skills/viral-video/references/models/capabilities.md)、[厂商与通道](../plugins/viral-video/skills/viral-video/references/providers.md)和[样片评估](../plugins/viral-video/skills/viral-video/references/models/evaluation.md)。型号与限额以当前安装版本的声明为准。

---

## 4. 端到端生产流水线与质量门禁状态机（Pipeline & Quality Gates）

### 4.1 Agent 主导的生产流程

[架构与控制权](../plugins/viral-video/skills/viral-video/references/architecture.md) 是六种模式共用的执行规范。每次工具返回后，Agent 检查结果并决定下一步。

| Python 审计范围 | 控制边界 |
|---|---|
| application/orchestrator、workflow、quality/inspection | 单命令分发，批量验收先检查就绪集合，外部建议与裁决分离，禁止代写稿件或证据 |
| application/production、compiler、worker | 批次摘要绑定镜头、轮次和审片选项，技术回执与阶段验收分离，连续性服务和补配音须显式选择 |
| adapters/review、providers/{bailian,minimax,volc_ark,http} | 审片错误直接返回，只允许对已知的幂等轮询和下载操作进行有界传输重试 |
| 批次执行、媒体处理、存储与 viewer | 允许批内并发、帧接续、编码检查、原任务恢复、快照与审片页刷新，不触发下一阶段 |


[六个模式包](../plugins/viral-video/skills/viral-video/modes)各自声明 `workflow.json`。下表用 **+** 表示同层可并行，用 **→** 表示前一层全部通过后才能继续。辅助模式只为指定段落补充创作与验收要求。

| 主模式 | 到分镜前 | storyboard 后、compile 前 | review 后、editing 前 |
|---|---|---|---|
| 短剧 drama | creative → script → 五项筹备 | 直接编译 | 直接剪辑 |
| 电影 cinematic、广告 commercial | creative + research → script → 五项筹备 | 直接编译 | 直接剪辑 |
| 纪录片 documentary | research → facts + creative → script → voice | assets | sound + factcheck |
| 科普 educational | research → facts + creative → script → voice | graphics + assets | sound + factcheck |
| 氛围 atmospheric | creative → sound + scene | 直接编译 | 直接剪辑 |

五项筹备为 `character + scene + prop + voice + sound`。六种模式共享 **compile → animatic → render → review** 和 **editing → timeline → subtitle → quality → delivery**。无字幕也要记录决定。先验收母版，再对同一母版执行 `run delivery`。阶段名称与制作命令分开，`run delivery` 完成后仍须验收 `delivery`。

### 4.2 正式音轨、角色声音与帧同步

```mermaid
flowchart TD
    A["Agent 确认正式母带、起点、镜长与转场"] --> B["全片有序分镜 → 30 fps 帧时钟"]
    B --> C["media slice-audio → 切片、sync_plan.json、audio_slices.json"]
    C --> D["写回场景 audio_sync 和 sync → 重新 compile"]
    V["项目 cast 下的角色声音档案 → speaker_id、口音与发音"] --> D
    D --> E{"模型满足主次同步要求？"}
    E -.->|不足| X["Agent 调整方案或停止，保留严格要求"]
    E -->|满足| F["预演、预估、制作、选择候选"]
    F --> G["sync-preview ID → 正式音轨审片副本"]
    G --> H{"Agent 检查时间、口型、身份、口音与表演"}
    H -.->|时钟或母带变化| A
    H -.->|候选表演问题| D
    H -->|写入绑定副本哈希的 PASS 评估| I["验收 review → 完成模式余项"]
    I --> J["stitch 复用母带偏移与转场 → 检查 .shots.json 入点"]
    J --> K["复听终混及两个导出版本"]
```

- 上图适用于绑定驱动切片的 `r2v` 镜头。首次本地编译可先获得全片镜长。即使仅切部分镜头，也要按完整顺序计算时间。普通现场原声无需强制重配。
- `strict` 按主次事件检查 `audio_ref` 和口型、演唱、演奏或节拍能力。`reference` 需要复核警告。声音样本用于身份参考，驱动切片用于时间对齐，上传前分别核对授权与槽位。
- `sync-preview` 只创建本地副本。Agent 在 `sync_reports/<ID>.assessment.json` 中记录实检结果。测不到写明原因，不能填零误差。混音计划使用同一母带与起点，设置 `replace_clip_audio=true`、`bgm_loop=false`。注意保留需要的对白，避免被替换。逐镜入点允许一帧偏差，容器时长合格也要独立核对口型。仅调音量时先重混复听。
- [音画同步操作](../plugins/viral-video/skills/viral-video/references/craft/audio_sync.md) · [角色声音档案](../plugins/viral-video/skills/viral-video/references/craft/voice_consistency.md) · [帧时钟实现](../plugins/viral-video/skills/viral-video/viral_video/domain/sync.py) · [母带与切片核验](../plugins/viral-video/skills/viral-video/viral_video/storage/sync_store.py)

### 4.3 物理计划、视觉取证与严格验收

[打开工作流 03C](workflow.html#physics) · [查看规则定义](../plugins/viral-video/skills/viral-video/config/physics_rules.json) · [查看契约与评估示例](../plugins/viral-video/skills/viral-video/references/craft/physical_reality.md)

**物理复核贯穿既有阶段。** Python 从整集分镜推断检查项、生成约束并校验证据。Agent 或受委托的视觉模型判断画面是否违背物理规律。六种模式继续使用各自的阶段依赖图。

例如，S01-003 中演员从支架拿起吉他，S01-004 切到手部近景。两镜引用同一道具时，即使第二镜只写了“手部特写”，整集分析也会激活 `state_conservation`。预演检查琴身朝向，审片时连看前镜末帧和后镜首帧，确认支架已经空出，演员手中的吉他没有重复出现。

```mermaid
flowchart TD
    R["内置 → 用户 → 项目规则"] --> P["整集分析 · 场景、共享道具、动作与显式契约"]
    S["场景源稿 · shot.physics"] --> P
    P --> C{"严格镜头均有检查项？"}
    C -.->|否| S
    C -->|是| F["compile → physics_plan.json"]
    F --> G["guardrails → 预演与生成提示词"]
    F --> H["observation_plan → 取证相位与采样帧率"]
    F --> I["checks → 复核要求与评分上限"]
    G --> A["预演图 → 局部放大核查"]
    H --> V["获选镜头 → 五相条带与连续采样"]
    I --> J["审片者对照原片、相邻镜头与证据"]
    V --> J
    J --> Q{"该镜头启用 strict？"}
    Q -->|是| E["逐项记录观察 → 校验当前计划、视频与两份探针"]
    E -.->|证据过期| V
    E -->|有效| W["提交 review 阶段证据"]
    Q -->|否| W
    A --> B["提交 animatic 阶段证据"]
```

#### 规则如何进入生产

1. [配置加载](../plugins/viral-video/skills/viral-video/viral_video/core/physics_config.py)依次读取技能目录 `config/physics_rules.json`、用户配置目录和项目根目录的同名文件。标量由后层覆盖，触发条件与编写要求去重追加，案例按 ID 更新。用 `physics rules` 查看合并结果与来源。
2. [领域计算](../plugins/viral-video/skills/viral-video/viral_video/domain/physics.py)结合结构关系、语义线索与 `shot.physics` 生成每镜计划。内置六类检查覆盖朝向、功能面接触、重力与流体、刚体与关节、光影与环境、实体守恒与因果。项目可扩展规则族。若 `strict: true` 且未命中任何规则，须补充有效的 `invariants` 或修正分镜后再编译。
3. [生产调度](../plugins/viral-video/skills/viral-video/viral_video/application/production.py)在首次编译和复用编译结果时都核对并保存 `physics_plan.json`。它按镜头 ID 组织检查要求，与冻结渲染批次的 `execution_plan.json` 分开。预演、生成和审片使用同一套整集分析逻辑。生产时发现计划缺失或过期，先运行 `compile`。
4. [审片适配器](../plugins/viral-video/skills/viral-video/viral_video/adapters/review.py)向外部审片模型提供激活的检查项。模型在 `physics_violations` 返回违规规则族时，按 `veto_axis` 和 `veto_max_score` 限制对应维度得分并拒绝候选。未声明的规则族会触发审片错误。

#### 哪些证据才能放行

只要整集有任一规则激活，`animatic`、`review`、`quality` 就会增加 `world_physics` 证据项。编译预警用于提示补写动作条件。单镜 `ACCEPT`、严格镜头的物理评估 `PASS` 和阶段 `PASS` 分别记录。

| 时点 | 实物与检查动作 |
|---|---|
| 静帧预演 | [本地探针](../plugins/viral-video/skills/viral-video/viral_video/media/physics_probe.py)在有分镜图时输出 `<ID>_animatic_probe.png`。放大检查朝向、遮挡和接触位置，运动留到成片复核。 |
| 获选后 | 对当前版本运行 `physics probe --shot ID`。在 `physics_reports/` 查看 `<ID>_video_probe.png` 的 0%、25%、50%、75%、95% 五帧和 `<ID>_samples.mp4` 静音预览。采样取激活规则中最高的 `video_min_fps`，默认 3，允许 3–30。原片帧率较低时可能重复帧。 |
| 严格镜头 | [证据校验](../plugins/viral-video/skills/viral-video/viral_video/storage/physics_store.py)依据当前计划重新核对检查集合。将报告 `<ID>.json` 的 `video_probe_sha256` 和 `evidence_sha256` 分别填入 `<ID>.assessment.json` 的 `probe_sha256` 和 `evidence_sha256`。按 `required_fields` 逐项填写不同的 `observations`，每项至少 6 个字符，实检通过才写 `verdict: PASS`。 |
| 阶段验收 | [质量门禁](../plugins/viral-video/skills/viral-video/viral_video/quality/inspection.py)在 `finish review` 时核查获选文件与严格评估。再按验收单提交阶段证据。兼有音画同步要求时，还需独立完成 `sync_reports/` 复核。 |

#### 变更后从哪里恢复

| 变更 | 受影响的依据 | Agent 的下一步 |
|---|---|---|
| 生成约束改变 | `generation_hash` 进入编译签名及相关 AI 镜头的生产指纹 | 重编后查看 `status`，复查受影响镜头与尾帧依赖，再估价。 |
| 静帧检查要求改变 | `animatic_hash` 进入预演签名 | 重编并复查构图和局部细节，按依赖图补交后续证据。 |
| 视频检查、评分或采样策略改变 | `inspection_hash` 进入审片、整片验收签名及严格评估摘要 | 重编后重取证、重评估。仅调整采样率不改变生成约束。 |
| 视频替换或探针损坏 | 联合摘要绑定镜号、检查指纹、视频、条带和连续采样 | 确认获选版本后重跑探针。即使五帧相同，换片后也不能复用旧评估。 |
| 仅追加案例描述 | `failure_archetypes` 不参与规则指纹 | 用 `physics record-case` 记录经验。若同时添加 `--trigger`，再用 `physics profile` 检查命中变化。 |

已有项目升级后先运行 `compile`。只有图片摘要的旧版严格评估需要重新取证。可用 [物理回归测试](../tests/prop_physics.py)核对跨镜触发、联合摘要、采样与规则变更行为。

### 4.4 阶段验收门禁状态机（`finish` / `assess` / `checkpoint`）

区分三类结果。技术回执说明命令执行情况，单镜 `ACCEPT` 表示候选获选，阶段 `PASS` 需要独立证据。即使批次带 `--with-review`，Agent 仍要分别验收 render 和 review。若远程任务为 `UNRESOLVED`，先用 `recover ID` 查原任务。

| 专项证据 | 涉及的阶段 |
|---|---|
| 摄影 camera | storyboard、compile、animatic、review、editing、quality |
| 音画 audio_sync | voice、sound、storyboard、compile、review、editing、quality |
| 选模 model_choice | storyboard、compile、render、review、quality |
| 物理 world_physics | 整集有激活规则时，animatic、review、quality |

以 [inspection.py](../plugins/viral-video/skills/viral-video/viral_video/quality/inspection.py) 合并的 `criteria` 为准。每个阶段均受证据绑定门禁约束（拒绝 1 字节占位文件、跨阶段复用文件、敷衍占位证据及重复套话），并在前置动态文件集合增删时自动使旧凭据失效。为避免级联返工并压缩流程耗时，4.0 架构引入以下增强：
- **精准签名作用域与派生文件解耦**：`research`/`facts` 对 `creative_plan.json` 忽略延展叙事字段（`title`/`hook`/`emotional_arc` 等），对 `media_sources.json` 仅校验 `topic`/`verified_facts`/`real_media_not_applicable_reason`（追加 `sourcing_decisions`/`assets` 不触发失效）；`compile` 合并场景稿写入 `compiled_script.md` 而不覆写已定稿 `script.md`；修改 `subtitle_options` 不失效上游镜头；`delivery` 签名完全脱离 `cwd`。
- **批量提交与并发出图**：`checkpoint <batch.json>` 仅接收批次开始时已就绪的不同阶段，逐项检查证据。`storyboard animatic --generate --concurrency N` 与 `run/preview image-batch` 支持按 `depends_on` 分波并发出图与 `@<id>` 引用解析，底层 `telemetry.py` 通过线程锁 + `fcntl.flock` 保障 `model_calls.jsonl` 并发写入完整性。
- **配音/混音解耦与原生动态混音**：支持将 `audio_plan.json` 拆分为 `voice_plan.json`（`voice` 阶段）与 `mix_plan.json`（`sound` 阶段），修改 BGM/音效不失效 `voice` 凭据；`media/engine.py` 原生支持 `mute_shots`/`mute_windows`/`mute_fade_s`、`duck_on_speech`/`duck_shots`/`duck_gain`、`fade_in_s`/`fade_out_s` 与 EBU R128 `loudnorm`，无需手工拼接复杂 FFmpeg 命令。
- **真实用量遥测与费用汇总**：`openai responses create --format json` 捕获真实返回 `model` 与 token `usage`（含 `reasoning_tokens`），图像/视频/语音通道统一记录单位用量；`catalog.py` 纯数据声明参考单价，`scripts/viral <P> cost` 与 `production_report.json["cost_summary"]` 提供分模型/分阶段耗时与估算费用。

```mermaid
stateDiagram-v2
    [*] --> BLOCKED: 前置阶段未通过
    BLOCKED --> READY: 全部前置阶段 PASS 且指纹有效
    READY --> PENDING: 执行 finish STAGE FILE...
    READY --> PASS: finish STAGE --assess result.json 无新预警且证据合规
    READY --> REWORK: 实物检查发现缺陷
    READY --> ERROR: 开单校验异常 (不重置返工计数)
    PENDING --> PASS: assess 核验 PASS
    PENDING --> REWORK: assess 判定 REWORK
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
        PLAN["initialPrompt.md · creative_plan.json · media_sources.json · cast/ · lore.md · physics_rules.json"]
        DB["production.db (SQLite 400 · PRAGMA trusted_schema=OFF · 0600 权限)"]
        LOCK["fcntl.flock 排他文件锁"]
        subgraph EP1["episode-001/ (按 episode 字段逻辑隔离)"]
            SRC["scenes/ · cast/ · movie-set/ · props/ · storyboard-panels/"]
            PHY["编译计划与视觉证据 · physics_plan.json · physics_reports/"]
            SNAP["只读投影快照: production_state.json · shots_state.json · shot_registry.json"]
            LOGS["logs/model_calls.jsonl (脱敏全量模型调用遥测)"]
            OUT["clips/ · viral-clips/ · sync_reports/ · delivery-vN/ · viewer.html"]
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
