# 音画同步与正式音轨审片

Agent 决定声音来源、镜头边界、转场、精度、模型和返工范围。Python 只进行单次计算、校验、生成审片副本或执行指定批次。任何检测缺失都不能记录成零误差。

## 先定需要同步的事件

| 主类型 | Agent 查看什么 | 严格驱动要求的模型特性 |
|---|---|---|
| ambient | 空间、环境底噪、场景切换 | 无 |
| narration | 关键词与对应画面，目标差值不超过 300ms | 无 |
| dialogue | 指定人物、起音、闭唇、句尾、抢话 | lip_sync |
| singing | 人声音节、换气、拖音与伴奏空隙 | singing_sync |
| instrument | 击打、拨弦和按键接触时刻 | instrument_sync |
| beat | 动作重心、剪辑落点、节拍 | beat_sync |

有同步要求时，在场景源 JSON 的镜头上声明。例如

```json
{
  "kind": "r2v",
  "audio_sync": "audio_refs/S01-001_sync.wav",
  "sync": {
    "primary": "singing",
    "secondary": ["instrument"],
    "speaker_id": "lead",
    "visible_mouth": true,
    "precision": "strict",
    "attach_voice_reference": false
  }
}
```

对白和演唱需[角色声音档案](voice_consistency.md)。设定强驱动后，除 audio_ref 外还须满足主次类型要求。仅对经过验证的适配器声明对应 features。内置模型没有验证过的能力保持未知。若无可用模型，由 Agent 重新规划，禁止脚本静默降级。明确接受参考精度时可选 reference，需回应编译警告和逐镜复核。旧镜头只填 audio_sync 时也按参考精度处理。普通现场对白、画外旁白或纯环境素材无需强制重配音。

## 先规划后切片

1. Agent 用全片有序 shots 清单（每项至少有 id、duration）制作剪辑草案。可使用首次本地编译的 storyboard.json，首次编译不要写未生成的切片路径。先确认源音频授权和正式版本。连续母带应包含最终要保留的对白、演唱或旁白。
2. 以 30 FPS 规划，转场须为整数帧。下例从源文件第 1 秒开始，相邻镜头重叠 6 帧。无叠化时省略两处 --crossfade。--shots 仅筛选要切的镜头，时钟始终覆盖完整分镜。每轮用新输出目录，避免覆盖旧切片。

```sh
"$R" "$P" media slice-audio "$MASTER_WAV" --storyboard "$E/storyboard.json" --out-dir "$E/audio_refs" --start 1 --crossfade 0.2
```

3. 读取输出目录的 sync_plan.json 与 audio_slices.json。将切片路径和 sync 写回 scenes/scene-NN.json，重新 compile。mix_plan.json 使用同一绝对路径的 bgm，设 replace_clip_audio=true、bgm_loop=false、bgm_start_s=1。若切片使用 --max-end，bgm_end_s 必须等于计划中的 stop_timeline_s（源止点减源起点）。强同步优先无损 WAV。保留原声窗口、静音、闪避和淡出会改变终混，需检查是否双声或吞字。替换全片原声会同时压掉逐镜配音，必须事先将需要保留的对白混入母带或规划保留窗口。
4. 预估、生成和逐镜选定候选后，对每个绑定切片的镜头单独执行下列命令。它只创建本地副本，不提交审片服务。原候选 ACCEPT 仍需通过 review 阶段。

```sh
"$R" "$P" sync-preview S01-001
```

## 审片与证据

播放 sync_reports/S01-001.mp4，结合相邻镜头看连续表演。先正常速度试听，再对人声起止、闭唇、节拍等事件逐帧核查。记录画面事件时间减声音时间，正数表示画面较晚。对白目标 ≤120ms、演唱近景目标 ≤80ms，均为人工复核目标。只在确实可以测量时填写数值。侧脸、遮挡、画外音需记录可观察范围。不要从容器时长推断口型合格。

Agent 写 sync_reports/S01-001.assessment.json。preview_sha256 取自同目录技术报告。verdict 仅在实检通过时写 PASS，失败写 REWORK，不能判断写 UNKNOWN。逐项提供不同的具体证据，不适用时写出镜号和原因。

| 字段 | 内容 |
|---|---|
| timing | 镜号、画面与声音的事件时间，或无法测量的原因 |
| mouth | 正确发声者、可见口型、停顿或遮挡 |
| identity | 对照片段、音色和说话人 |
| accent | 词句读音、地域口音、配音与原声区分 |
| delivery | 语气、节奏、环境衔接与跨镜比较 |

Agent 决定重做或提交 finish review。按同一转场执行 stitch --crossfade 0.2。editing 提交母版并保留同名 .shots.json。对比实测入点和计划，逐镜允许一帧误差。复听混音及两版导出，尤其是转场、留声窗口与尾段。总长差、起始 PTS、逐镜入点、内容同步分别判断。技术流时长差上限为合成 60ms、验收 80ms。无可靠时长或 PTS 时先排障。

母带、入点、镜长、顺序或叠化变更后由 Agent 重算切片，对比哈希，检查受影响镜头。纯音量调整优先重混与复听。禁止脚本自行重投。

## 模型决策

Agent 依据[模型选择与验证](../models/audio_visual.md)复核摄影、角色与音画要求。先用 models audit 核对编译后的需求，再检查 estimate.decisions。模型硬条件不足时返回 Agent，禁止静默换模或复投。按阶段记录 model_choice 证据。
