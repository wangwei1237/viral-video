# viral-video

输入一个选题，交给 Agent 策划和制作一条 60 秒内的竖版视频。支持短剧、电影、纪录片、科普、商业广告和氛围短片。Agent 根据题材独立选择叙事方式和风格，可调用千禧年电视购物广告专用风格包。

```text
/viral-video 假如 2001 年的电视购物开始推销一台会写代码的电脑
```

默认交付 720×1280、30 fps 双版成片、封面、时间轴、字幕和文案。六种模式共用 `scripts/viral` 入口，无需安装其他 Skill。查看[系统架构](docs/ARCHITECTURE.md)、[离线工作流](docs/workflow.html)和[来源与授权](plugins/viral-video/skills/viral-video/NOTICE.md)。

## 4.0.10 新增物理复核

当演员拿起吉他，切到手部特写时，支架上的吉他是否还在？手指是否落在琴弦上？系统会结合整集分镜和共享道具识别风险，把约束写入预演与生成提示词，再为审片者提供局部放大图、五相条带和连续采样视频。实际画面由 Agent 或受委托的视觉模型判断。

| 制作时点 | 操作与结果 |
|---|---|
| 编译前 | 用 `physics profile` 查看朝向、功能面接触、重力与流体、刚体与关节、光影与环境、实体守恒与因果六类风险。 |
| 编译与预演 | `compile` 写入整集 `physics_plan.json`。有预演图后，运行 `physics probe --shot S01-004` 放大检查局部细节。 |
| 获选后 | 对当前镜头再次运行探针，对照原片和相邻镜头复核。严格镜头需在 `physics_reports/` 提交逐项观察，绑定当前视频、检查计划及探针。 |

**升级已有项目**时先重新运行 `compile`。仅绑定图片摘要的旧版严格评估需重新取证。远程安装命令指向已发布版本，测试本地改动请使用仓库中的安装脚本。

[查看 03C 物理复核流程](docs/workflow.html#physics) · [分镜契约与验收示例](plugins/viral-video/skills/viral-video/references/craft/physical_reality.md) · [内置物理规则](plugins/viral-video/skills/viral-video/config/physics_rules.json)

## 实际效果与交付能力

只需给出一段选题与核心要点（例如「小奶猫对着小奶狗发出三种不同情绪叫声，反差萌拉满」），Skill 即可端到端跑完策划、调研、三库设定、分镜预演、视频渲染、音画混剪、自适应字幕与整片验收，并自动生成离线审片页 `viewer.html`。以下为 3.0.1 实测项目（3 场 9 镜、44.4 秒竖版短片，**19/19 质量门禁全部 `ACCEPTED`**，九维验收 **95.8 / 100**）的实际效果：

### 成片封面与四拍关键帧（9:16 发行版实渲截帧）

![封面与四拍成片截帧：封面、讨食叫声、警惕奶凶、撒娇呼噜、鼻尖贴贴](docs/images/showcase-frames.jpg)

> 从左至右：9:16 自动生成封面（`cover.png`）、前 3 秒讨食奶音钩子、中段飞机耳奶凶哈气、撒娇蹭爪呼噜与结尾鼻尖贴贴情绪定格。全片主体花色、地毯光色与 180° 轴线高度锁定，自适应字幕统一落位底部安全区且零遮脸。

| 环节 | 实际产出与控制效果 |
|---|---|
| **自主导演与模式组合** | 内部对比多套叙事方案并自动选型（如主模式 `cinematic` + 辅模式 `documentary` / `drama` + 自定义自然光居家实拍风格），明确前 3 秒钩子、四拍情绪曲线与镜头数，写入 `creative_plan.json` 贯通全链路。 |
| **事实核验与素材透明** | 自动核验领域事实并留存出处与日期；优先检索无水印公开实拍/音频素材，若无匹配实材或网络受限则显式标记 `ai_fallback`、保留检索词与降级原因于 `media_sources.json`，不假称实拍。 |
| **三库资产与静态预演** | 先产出并审核角色三视图（`cast/`）、场景空镜（`movie-set/`）与核心道具（`props/`），再生成 9 张 9:16 静态分镜（Animatic）锁定构图、180° 空间轴线与底部字幕留白后才提交视频渲染，显著降低角色漂移与跳轴。 |
| **多模态渲染与逐镜审片** | 结合三库参考图与静态分镜提交 `r2v` 批量渲染，逐镜复核首中尾帧与原生音频（实测 9 镜均 9.2–9.6 分 `ACCEPT`，0 黑帧、0 畸变）；核心声音镜保留纯净原生声（讨食奶叫 / 飞机耳哈气 / 蹭爪呼噜），过渡与收尾叠加克制旁白与轻柔底乐，两遍响度校准稳定在 `-15.04 LUFS` / `-1.42 dBTP`。 |
| **自适应字幕与双版成片** | 自动抽帧渲染多套候选字幕对比图（`preview/compare.png`）并实帧复核，择优统一落位安全区、避让主体与人脸；同步导出同音轨同帧数的发行版 `final.mp4` 与零字干净母版 `final_clean.mp4`（`720×1280`、30 fps、H.264/AAC、`faststart`）。 |
| **运营交付包与离线审片页** | 一次交付 9:16 封面（`cover.png`）、`speech.srt` / `speech.ass`、`timeline.json`、小红书与抖音双平台标题/正文/互动评论/标签（`social_copy.md`）及九维验收报告（`quality_report.md`）；并在各里程碑自动刷新单文件离线 `viewer.html`，集中回看成片、19 阶段审查证据、三库素材、逐镜多版本评分与 `production.db` / `model_calls.jsonl` 全量调用账本。 |

### 自动生成的离线审片页（`viewer.html`）

<details open>
<summary><b>1. 双版成片交付对比（发行版 <code>final.mp4</code> vs 零字干净母版 <code>final_clean.mp4</code>）</b></summary>

![离线审片页：Final & Delivery 同帧双版成片对比（左侧带字幕发行版，右侧零字干净母版）](docs/images/viewer-final.jpg)

</details>

<details open>
<summary><b>2. 质检门禁与分阶段审查证据（3.0 Quality Gates · 19/19 <code>ACCEPTED</code>）</b></summary>

![离线审片页：3.0 19/19 质量门禁与 Stage Inspection Evidence 审查证据](docs/images/viewer-gates.jpg)

</details>

<details>
<summary><b>3. 策划方案总览（<code>Creative Plan &amp; 3.0 Pipeline</code>）</b></summary>

![离线审片页：Creative Plan 与 3.0 19/19 质量门禁看板](docs/images/viewer-pipeline.jpg)

</details>

<details>
<summary><b>4. 三库设定资产（角色三视图 / 场景 / 道具）</b></summary>

![离线审片页：Cast 角色三视图与视觉锚点设定](docs/images/viewer-assets.jpg)

</details>

<details>
<summary><b>5. 逐镜视频预览、三库绑定与多维审片评分</b></summary>

![离线审片页：Shots 逐镜视频、三库绑定标签与 9.5 分 ACCEPT 审片记录](docs/images/viewer-shots.jpg)

</details>

## 原生插件版（推荐）

需要 Git、Python 3.10+、Bash 和相应客户端 CLI。Antigravity 还需要 curl。正式制片前按下方说明准备模型权限。安装和升级均不会生成视频。不要把同一客户端的旧目录版与插件版叠加使用，迁移时先自行备份并移出旧目录，避免重复入口。

### 一键安装

安装前会自动检测必需依赖（`git`、`ffmpeg`/`ffprobe` 含 `libass`、`Pillow` 独立 venv、远程安装所需的 `curl`），并**让用户按需选择要安装的模型厂商 CLI**（支持阿里云百炼 `bl`、OpenAI `openai`、MiniMax `mmx`、火山引擎方舟 `arkcli`）：交互终端下会展示四家 CLI 当前检测状态并提供多选菜单；非交互或脚本环境可通过 `--clis bl,openai,mmx,arkcli`（或 `all` / `none`，别名 `--providers` / 环境变量 `VIRAL_INSTALL_CLIS`）显式指定，选择结果会保存在 `$VIRAL_HOME/cli_selection.json`。**若缺少必需依赖会先自动补装并复核，必需项未就绪则中止安装**。默认针对 PATH 中可用的 `agy`、`claude` 和 `codex`，限定单个客户端可在末尾加 `--agent codex`、`--agent claude` 或 `--agent antigravity`；本地未推送版本可用 `--local` 从当前仓库直接安装，离线/手动管理环境可用 `--skip-deps` 跳过依赖检查。

```bash
# 交互式选择要安装的厂商 CLI 并安装插件
git clone https://github.com/wangwei1237/viral-video.git && cd viral-video && ./marketplace.sh install

# 或通过 --clis 显式指定要安装的厂商 CLI（支持 bl / openai / mmx / arkcli / all / none）
./marketplace.sh install --clis mmx,arkcli
```

已有仓库先执行 `git pull --ff-only` 获取最新管理脚本。在仓库目录执行以下命令：

```bash
./marketplace.sh install --agent claude
./marketplace.sh install --agent antigravity --local
./marketplace.sh status
./marketplace.sh upgrade
./marketplace.sh upgrade --agent codex
```

**升级仅操作已安装、已启用的 viral-video 插件。** 不安装缺失客户端，不执行 deps、doctor 或软件包管理器，不更新本地仓库及管理脚本。插件缓存由客户端维护，不要直接在缓存里修改。安装或升级后重开会话（Claude Code 可执行 `/reload-plugins`），在插件或技能列表中确认入口。Claude Code 的插件命令可能带命名空间，例如 `/viral-video:viral-video`，Codex 可从技能列表选择。

### 客户端原生命令

**Claude Code** 使用 [.claude-plugin/marketplace.json](.claude-plugin/marketplace.json)。在 Claude Code 中执行：

```text
/plugin marketplace add https://github.com/wangwei1237/viral-video.git
/plugin install viral-video@viral-video-market
```

在 `/plugin` → Marketplaces → viral-video-market 启用市场自动更新。该市场仅含本插件。手动更新使用 `claude plugin marketplace update viral-video-market && claude plugin update viral-video@viral-video-market`，随后执行 `/reload-plugins` 或重开会话。详见 [Claude Code 文档](https://code.claude.com/docs/en/plugins/install)。

**Codex** 使用 [.agents/plugins/marketplace.json](.agents/plugins/marketplace.json)。原生 CLI 安装：

```bash
codex plugin marketplace add https://github.com/wangwei1237/viral-video.git
codex plugin add viral-video@viral-video-market
```

更新用 `codex plugin marketplace upgrade viral-video-market && codex plugin add viral-video@viral-video-market`。第一步刷新快照，第二步让插件缓存使用新版。[官方插件市场文档](https://developers.openai.com/plugins/build/plugins)

**Antigravity** 的自定义目录为 [.antigravity-plugin/marketplace.json](.antigravity-plugin/marketplace.json)，插件清单包含图标与快捷提示，可用 `agy plugin validate plugins/viral-video --strict` 与 `agy plugin validate .antigravity-plugin/marketplace.json --strict` 检查。当前 `agy` 未提供注册第三方自定义市场或独立 `update` 子命令，因此适配器从同一 Git 提交读取本仓库目录和 ZIP，校验 SHA256 与版本，再用原生 `agy plugin install` 安装或替换（不会将自定义目录加入 Google 官方商店）。本地安装或测试未推送改动时可直接执行 `./marketplace.sh install --agent antigravity --local` 或 `agy plugin install "$PWD/plugins/viral-video"`。[官方插件文档](https://antigravity.google/docs/plugins/)

**Cursor** 已提供原生插件清单 [.cursor-plugin/marketplace.json](.cursor-plugin/marketplace.json) 与 [plugins/viral-video/.cursor-plugin/plugin.json](plugins/viral-video/.cursor-plugin/plugin.json)，可在 Cursor 的 Customize / `/plugin` 面板从本仓库接入，或使用下方传统目录版安装（`./install.sh install --agent cursor`）。

**提示**：若跳过 `./marketplace.sh install` 直接通过客户端原生市场安装，请在首次制片前运行一次 `./install.sh deps` 补全本地 FFmpeg/Pillow/模型 CLI 依赖。

### 可选每日更新

默认关闭。Claude Code 建议使用上面的原生市场开关。macOS 上可通过用户级 LaunchAgent 每 86400 秒调用同一条定向升级命令。仅对自己信任的仓库启用，未来新版本将无需逐次确认。使用同一 --agent 关闭。不要给同一客户端同时安排多个更新任务。

```bash
./marketplace.sh auto-on --agent antigravity
./marketplace.sh auto-on --agent codex
./marketplace.sh auto-off --agent codex
./marketplace.sh auto-off --agent antigravity
```

不带 --agent 时管理单独的 all 任务，覆盖三个客户端。任务使用当前用户、默认客户端配置、启用时的 PATH 和更新器副本；修改更新器后关闭再开启。日志位于 ~/.local/share/viral-video-updater/目标名/。Linux 可用 crontab 调度 `/绝对路径/marketplace.sh upgrade --agent codex`，需确保定时环境 PATH 包含客户端程序。重开客户端会话加载新版本。

### 发布维护

插件唯一源码在 `plugins/viral-video/skills/viral-video`。修改后同步递增 `viral_video/core/version.py` 与 `plugins/viral-video` 下四个隐藏清单（`.antigravity-plugin`、`.claude-plugin`、`.codex-plugin`、`.cursor-plugin`）的 `version`，运行 `python3 -B tools/package.py` 重建 Antigravity 版本包和目录（保留历史版本 ZIP）。运行 `python3 -B tests/architecture.py`、`python3 -B tests/native.py`、`bash tests/upgrade.sh`、`agy plugin validate plugins/viral-video --strict` 及 `claude plugin validate .claude-plugin/marketplace.json`。将清单、源码和新 ZIP 一起提交。远程目录校验需等 ZIP 推送后进行。

## 传统目录版安装（兼容 Cursor / Gemini CLI）


适用于 macOS、Linux 与 WSL 的 Bash 环境，先准备 Git、Python 3.10+（含 venv）。macOS 建议先准备 Homebrew。安装前会自动检测依赖工具与模型 CLI，先补装缺失依赖并复核通过后再写入技能目录。已有手动安装请先看下方的迁移说明。

```bash
git clone https://github.com/wangwei1237/viral-video.git && cd viral-video && ./install.sh install
```

只装一个时，在上面命令末尾追加 `--agent codex` 等参数。默认 all 会创建全部目录，包括尚未安装的 Agent。重开 Agent 会话后，按客户端的技能列表调用。

| 客户端 | --agent | 用户级目录 | 调用提示 |
|---|---|---|---|
| Antigravity | antigravity | ~/.gemini/config/skills/viral-video | /viral-video 选题 |
| Codex | codex | ~/.agents/skills/viral-video | $viral-video 选题 |
| Claude Code | claude | ~/.claude/skills/viral-video | /viral-video 选题 |
| Cursor | cursor | ~/.cursor/skills/viral-video | 在技能列表选择 viral-video |
| Gemini CLI | gemini | ~/.gemini/skills/viral-video | 在技能列表选择 viral-video |

部分客户端也会扫描共享的 ~/.agents/skills。若出现重复入口，只保留一个发现路径。安装器写入本机绝对路径，请在目标设备运行安装器，不要直接复制安装后的文件夹。目录写入已测试，各客户端的实际发现和命令展示受其版本及设置影响。

## 登录与费用

安装、自检和升级不会生成视频。正式制作会把选题、参考素材等发给所用模型服务，可能产生图片、配音和视频费用。确认素材权限和账号额度后再开始。安装器不收集凭据。不要在仓库中保存密钥、配置文件或个人音色 ID。

```bash
export PATH="$HOME/.local/share/viral-video/venv/bin:$HOME/.local/share/viral-video/bin:$PATH:$HOME/.local/bin:$HOME/.npm-global/bin"
bl auth login          # 阿里云百炼 CLI
openai help setup      # OpenAI CLI
mmx auth login         # MiniMax CLI
arkcli auth login      # 火山引擎方舟 CLI
./install.sh doctor
```

按所选厂商配置对应账号即可（无需全部登录）。自检通过不代表模型授权或余额充足。

## 传统目录版管理与升级

在克隆目录执行。**升级只同步已受管的 viral-video 文件**。不会安装到新客户端，不执行依赖自检，不安装、更新或替换任何外部工具。首次升级建议先运行 `git pull --ff-only`。

```bash
./install.sh doctor
./install.sh deps                          # 交互式勾选需要安装的厂商 CLI
./install.sh deps --clis bl,mmx,arkcli     # 非交互显式指定要安装的厂商 CLI
./install.sh install --agent antigravity --clis mmx,arkcli
./install.sh upgrade --agent antigravity
./install.sh upgrade
```

- `install` 默认先检查核心依赖并按用户所选（交互菜单或 `--clis` / `VIRAL_INSTALL_CLIS`）补装厂商 CLI，必需项未就绪则中止安装且不写入技能文件（`--with-deps` 保留为兼容别名；如需手动管理依赖可显式加 `--skip-deps`）。`deps` 可单独重选并补齐厂商 CLI。现有依赖如需升级请独立管理。
- `upgrade` 先对当前分支执行 `git pull --ff-only`，再同步已有受管安装。`upgrade` 不接受 `--with-deps`、`--skip-deps` 或 `--clis`。建议保留 `main` 分支。无变化时跳过替换。
- 已有手动安装或本地修改会中止覆盖。检查差异后可运行 `./install.sh install --agent antigravity --replace`。替换前会将旧目录移动到安装根目录上一级的 `viral-video-backups/时间戳/`。不跟随目标符号链接。还原时先移走新版，再把备份放回原位置。
- 卸载时移走表中对应的 `viral-video` 文件夹。共享运行环境位于 `~/.local/share/viral-video`，确认没有其他客户端使用后再移走。不会自动删除系统工具。

## 依赖如何准备

| 组件 | 安装前自动检查与按需补装行为 |
|---|---|
| Python、Git、Bash | 用户预装。Debian/Ubuntu 还需要 `python3-venv` |
| Pillow | 缺失时在独立 venv 中自动安装，不改系统 Python 包 |
| 模型与分镜 | 已内置，零第三方 pip 依赖（纯 Python 3.10+ 标准库 + Pillow），离线开箱即用 |
| FFmpeg、Node | 核心 `ffmpeg`（校验 `libass` 滤镜）与 `node` 缺失且有 Homebrew 时自动补装；其他系统输出对应安装指引 |
| OpenAI CLI (`openai`) | 用户选中 `openai` 且有 Homebrew 时自动执行 `brew install --cask openai`（并校验 `openai images generate/edit`） |
| 阿里云百炼 CLI (`bl`) | 用户选中 `bl` 且有 `npm` 时安装 `bailian-cli`（可用 `VIRAL_BAILIAN_CLI_SPEC` 覆盖）到独立目录 |
| MiniMax CLI (`mmx`) | 用户选中 `mmx` 且有 `npm` 时安装 `mmx-cli`（可用 `VIRAL_MMX_CLI_SPEC` 覆盖）到独立目录 |
| 火山引擎方舟 CLI (`arkcli`) | 用户选中 `arkcli` 且有 `npm` 时安装 `@volcengine/ark-cli`（`--include=optional --ignore-scripts`，可用 `VIRAL_ARKCLI_SPEC` 覆盖）到独立目录 |
| Chrome、中文字体 | 自行安装。完整 HTML 花字需要 Node 22+ 和 Chrome/Chromium。无浏览器时可降级为简化花字 |

Linux 推荐先装 git、python3-venv、ffmpeg（含 ffprobe 和 libass）、fontconfig、fonts-noto-cjk，再准备 [uv](https://docs.astral.sh/uv/)、Node/npm、[OpenAI CLI](https://developers.openai.com/api/reference/cli) 和 [百炼 CLI](https://bailian.aliyun.com/cli/install.md)。OpenAI CLI 必须支持 images generate 和 images edit。若 FFmpeg 自检显示缺少 libass，请换用含 ass 滤镜的构建。安装器不会自动使用 sudo 或替换 PATH 里已有的工具。

可通过 CHROME_PATH、Y2K_FONT、VIRAL_PROVIDERS_FILE 或 VIRAL_HOME 自定义路径。

## 制作与扩展

- [创作入口](plugins/viral-video/skills/viral-video/SKILL.md) · [统一时间轴](plugins/viral-video/skills/viral-video/references/production.md) · [自适应字幕](plugins/viral-video/skills/viral-video/references/subtitle_design.md)
- [风格注册表](plugins/viral-video/skills/viral-video/config/style_registry.json) · [千禧年广告包](plugins/viral-video/skills/viral-video/styles/y2k-tv-commercial/STYLE.md)
- 仅希望看方案时在选题后加「只预览脚本，不调用付费模型」。千禧年生活怀旧与电视购物风格独立判断。自定义风格不会自动写回全局设置。
- [系统架构全景](docs/ARCHITECTURE.md) · [模型适配](plugins/viral-video/skills/viral-video/references/providers.md) · [工作流与迁移](plugins/viral-video/skills/viral-video/references/operations.md)

## 本地验证

在仓库根目录运行以下测试。全套测试均直接基于标准 `python3 -B` 离线运行，不需要模型密钥或额外虚拟环境缓存。

```bash
python3 -B tests/architecture.py
python3 -B tests/workflow.py
python3 -B tests/independence.py
python3 -B tests/chain.py
python3 -B tests/narration.py
python3 -B tests/quality.py
python3 -B tests/prop_physics.py
python3 -B tests/audio_sync.py
python3 -B tests/sync_chain.py
python3 -B tests/model_evidence.py
python3 -B tests/motion.py
python3 -B tests/optimizations.py
python3 -B tests/gates.py
python3 -B tests/storage.py
python3 -B tests/contracts.py
python3 -B tests/native.py
bash tests/upgrade.sh
```

## 4.0 本地工作流与账本

一个项目共用一个根目录 `production.db` SQLite 账本，分集、任务、审核和预算按 `episode` 隔离，移动项目文件夹后可用 `relocate` 一键重绑定路径。用户配置独立于插件目录，升级不触碰用户项目和模型工具。查看 [生产与调度协议](plugins/viral-video/skills/viral-video/references/operations.md) 和 [质量验收与返工协议](plugins/viral-video/skills/viral-video/references/quality.md)。`finish` 发起验收（支持 `--assess` 单轮过审），`audit` 的 `accepted` 表示整片全链路门禁是否通过。

## 模型选择与验证

查看[逐镜选模操作](plugins/viral-video/skills/viral-video/references/models/selection.md)、[型号与官方依据](plugins/viral-video/skills/viral-video/references/models/catalog.md)及[系统架构](docs/ARCHITECTURE.md)。通过 `models describe` 和 `models compare` 核对接口与证据，编译后使用 `models audit` 或 `models match --shot ID` 检查限制。Agent 根据实际样片、授权和预算决定是否提交，能力查询不会触发生成。
