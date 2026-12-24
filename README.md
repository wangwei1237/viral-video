# viral-video

输入一个选题，交给 Agent 策划和制作一条 60 秒内的竖版视频。支持短剧、电影、纪录片、科普、商业广告和氛围短片。Agent 根据题材独立选择叙事方式和风格，可调用千禧年电视购物广告专用风格包。

```text
/viral-video 假如 2001 年的电视购物开始推销一台会写代码的电脑
```

默认交付 720×1280、30 fps 的字幕版与无后期文字版，以及封面、时间轴、字幕和发布文案。不会自动发布。图片由 OpenAI CLI 生成和编辑，分镜与合成使用 spark-video，视频模型指定 HappyWan。需要允许 Agent 执行本地命令。

## 快速安装

适用于 macOS、Linux 与 WSL 的 Bash 环境，先准备 Git、Python 3.10+（含 venv）。macOS 建议先准备 Homebrew。复制下面一行安装到表中全部目录。已有手动安装请先看下方的迁移说明。

```bash
git clone https://github.com/wangwei1237/viral-video.git && cd viral-video && ./install.sh install --with-deps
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
source plugins/viral-video/skills/viral-video/scripts/env.sh
openai help setup
openai auth status
bl auth login
./install.sh doctor
```

按 OpenAI CLI 的 setup 帮助配置自己的账号，并确保百炼账号有 HappyWan 和所需语音权限。自检通过不代表模型授权或余额充足。

## 管理与升级

在克隆目录执行。**升级只同步已受管的 viral-video 文件**。不会安装到新客户端，不执行依赖自检，不安装、更新或替换任何外部工具和 spark-video。首次从旧版迁移建议先运行 `git pull --ff-only`。

```bash
./install.sh doctor
./install.sh deps
./install.sh install --agent antigravity --with-deps
./install.sh upgrade --agent antigravity
./install.sh upgrade
```

- install 先检查环境，再写入技能。普通安装允许缺依赖；install --with-deps 先补缺失项，必需项检查失败则不写入技能。deps 可单独补缺，不替换已有 spark-video。现有依赖如需升级请独立管理。
- upgrade 先对当前分支执行 git pull --ff-only，再同步已有受管安装。upgrade 不接受 --with-deps。建议保留 main 分支。无变化时跳过替换。
- 已有手动安装或本地修改会中止覆盖。检查差异后可运行 `./install.sh install --agent antigravity --replace --with-deps`。替换前会将旧目录移动到安装根目录上一级的 viral-video-backups/时间戳/。不跟随目标符号链接。还原时先移走新版，再把备份放回原位置。
- 卸载时移走表中对应的 viral-video 文件夹。共享运行环境位于 ~/.local/share/viral-video，确认没有其他客户端使用后再移走。不会自动删除系统工具。

## 依赖如何准备

| 组件 | --with-deps / deps 行为 |
|---|---|
| Python、Git、Bash | 用户预装。Debian/Ubuntu 还需要 python3-venv |
| Pillow | 安装在独立 venv，不改系统 Python 包 |
| spark-video | 单独拉取固定提交，校验并应用本机兼容改动，不修改已有安装 |
| uv、FFmpeg、Node、OpenAI CLI | 有 Homebrew 时补装缺失命令，其他系统需自行安装 |
| 百炼 CLI | 缺少 bl 且有 npm 时安装 bailian-cli@2.27.0 到独立目录 |
| Chrome、中文字体 | 自行安装。完整 HTML 花字需要 Node 22+ 和 Chrome/Chromium。无浏览器时可降级为简化花字 |

Linux 推荐先装 git、python3-venv、ffmpeg（含 ffprobe 和 libass）、fontconfig、fonts-noto-cjk，再准备 [uv](https://docs.astral.sh/uv/)、Node/npm、[OpenAI CLI](https://developers.openai.com/api/reference/cli) 和 [百炼 CLI](https://bailian.aliyun.com/cli/install.md)。OpenAI CLI 必须支持 images generate 和 images edit。若 FFmpeg 自检显示缺少 libass，请换用含 ass 滤镜的构建。安装器不会自动使用 sudo 或替换 PATH 里已有的工具。

特殊路径可设环境变量 CHROME_PATH、Y2K_FONT、SPARK_VIDEO_SKILL_DIR 或 VIRAL_HOME。自定义变量需同时传给安装终端与 Agent。自行指定 spark-video 时需自行保证 HappyWan 兼容。若字体缺失，按本机可用中文字体调整候选方案。

## 制作与扩展

- [创作入口](plugins/viral-video/skills/viral-video/SKILL.md) · [统一时间轴](plugins/viral-video/skills/viral-video/references/production.md) · [自适应字幕](plugins/viral-video/skills/viral-video/references/subtitle_design.md)
- [风格注册表](plugins/viral-video/skills/viral-video/config/style_registry.json) · [千禧年广告包](plugins/viral-video/skills/viral-video/styles/y2k-tv-commercial/STYLE.md)
- 仅希望看方案时在选题后加「只预览脚本，不调用付费模型」。千禧年生活怀旧与电视购物风格独立判断。自定义风格不会自动写回全局设置。
- [spark-video 上游](https://github.com/JohnKeating1997/spark-video/tree/11589d4336a0f2e04e5ee262a797b3dbe5f87cfd) 单独下载。tools/spark-compat.json 记录针对该版本的 HappyWan 异步任务与导演字段适配。第三方工具、模型和素材遵循各自条款。
