# 导演视听与分镜 Schema 规范（Cinematography & Storyboard Schema）

本文仅定义导演阐述 `direction.json`、分场分镜 `scenes/scene-NN.json` 的严格数据结构与视听调度规则，不含命令行调用。

分镜前使用[摄影决策入口](camera/README.md)和本模式 CAMERA.md，先排[镜头组](camera/shot_sequence.md)，再写[提示词](camera/prompt_patterns.md)。可对照[完整镜头表](camera/examples.md)。逐镜以 narrative_purpose 说明信息变化，animatic_prompt 只写静态构图，prompt 明示主体动作、机位是否移动与落点。全片规则不得与单镜指令冲突。

## 一、导演视听阐述（`episode-NNN/direction.json`）

每集在分镜前建立一份 `direction.json`，离线审片页 `viewer.html` 直接读取以下四个顶层字段：

```json
{
  "tone_dimensions": {
    "primary": "冷峻克制",
    "secondary": "暗流悬疑"
  },
  "director_reference": "浅景深手持纪实感 + 冷暖色温空间对峙",
  "audiovisual_decisions": {
    "framing": "对峙段由中景缓慢推至近景，关键反应切特写",
    "lighting": "室内钨丝暖光与窗外冷蓝雨夜形成高反差轮廓",
    "audio": "突出环境雨声与器物摩擦声，对白留有呼吸停顿"
  },
  "imagery_system": {
    "motifs": [
      {
        "name": "停摆的旧怀表",
        "meaning": "主角被困在事故发生时刻的心理锚点",
        "landings": ["S01-001", "S02-003"]
      }
    ]
  }
}
```

## 二、分场分镜文件（`episode-NNN/scenes/scene-NN.json`）

每场剧本 `scene-NN.md` 对应同名 `scene-NN.json`，结构须严格符合 `Scene` 与 `Shot` 领域模型：

```json
{
  "scene": {
    "id": "S01",
    "name": "街角书店·雨夜",
    "description": "雨夜旧书店木质柜台前，暖黄台灯照亮桌面木纹，玻璃窗外雨水滑落映出冷色街灯。",
    "characters_present": ["林默"],
    "props_present": ["旧怀表-表盘碎裂"],
    "set_id": "街角书店-雨夜暖光",
    "bgm_track": null,
    "seed": null
  },
  "shots": [
    {
      "id": "S01-001",
      "scene": "S01",
      "narrative_purpose": "低机位近景推镜建立主角凝视碎裂怀表的悬念钩子",
      "prompt": "中近景缓慢推进，28岁的林默站在书店木柜台前低头凝视掌心碎裂的黄铜旧怀表，暖黄台灯勾勒侧脸轮廓，窗外雨影流动，干净原片无任何字幕文字水印，仅有细密雨声与轻微呼吸声。",
      "animatic_prompt": "中近景，28岁的林默站在旧书店木柜台前低头凝视掌心碎裂的黄铜怀表，暖黄台灯与冷蓝雨窗对比，无文字无边框。",
      "duration": 4,
      "kind": "r2v",
      "role": "drama",
      "narration_text": null,
      "narrator_voice": null,
      "characters": ["林默"],
      "props": ["旧怀表-表盘碎裂"],
      "ref_videos": [],
      "ref_audios": [],
      "audio_sync": null,
      "set_id": null,
      "use_prev_last_frame_as_first": false,
      "shot_group_id": "G01",
      "shot_group_role": "建立",
      "negative_prompt": null,
      "seed": null,
      "candidates": 1
    }
  ]
}
```

## 三、关键字段与模型兼容红线

1. **镜号与类型（`id` / `kind`）**：
   - `id` 固定为 `S<两位场号>-<三位镜号>`（如 `S01-001`）。
   - `kind` 仅填模型无关枚举 `"r2v"`（默认，挂载静态分镜及人物/场景/道具参考图）、`"i2v"`（首帧续接）或 `"t2v"`（纯文本无参考锁定），禁止写入具体厂商模型名。
2. **镜头组角色（`shot_group_role`）**：
   - 严格使用五个中文枚举之一：`"建立"`、`"递进"`、`"反应"`、`"对比"`、`"收尾"`（或 `null`），切勿填英文单词。
3. **链式续接与并发度（`use_prev_last_frame_as_first`）**：
   - 全片首镜、每场开篇首镜、机位发生跳切的反打镜以及所有 `role: "narration"` 旁白镜必须设为 `false`，从而切分为可并行渲染的独立镜头链组（Chain Groups）。
   - 仅当同一空间光态下需要严格承接上一镜最末帧姿态继续连续动作时设为 `true`；同一链组内的 `r2v` 镜头必须共享同一 `set_id` 光态。
4. **HappyWan 参数护栏**：
   - 当镜头路由至 `happywan`（默认百炼视频适配器）时，场景与镜头的 `seed` 及 `negative_prompt` **必须设为 `null`**；所有禁止项（如“干净原片，无烧录字幕、花字、贴纸、台标或水印”）直接写进正面 `prompt`。
5. **旁白模式与续接镜约定（`role` / `narration_text`）**：
   - `role: "drama"` 时 `narration_text` 必须为 `null`（角色台词或环境声写进 `prompt` 原生生成）。
   - `role: "narration"`（仅当分镜 `mode == "narration"` 时合法）必须填写非空 `narration_text`，建议单镜 3–6 秒；后期合成会自动按实测语音贴合，若旁白超出单镜模型时长上限，可渲染同镜号 `b` 续接片（`clips/<shot_id>b.mp4`）由混剪器自动叠化拼接。
6. **180 度空间轴线与单一主动作**：
   - 双人或多人对话严格保持同一侧摄影机轴线，利用建立镜头、过肩正反打与听者反应镜头衔接；每镜聚焦一个主动作与一种主导运镜，避免在同一短镜内塞入多段跳跃指令。
7. **物理世界不变量与可选 `physics` 契约**：
   - 凡镜头涉及非对称器物三维朝向（`frame_transform`）、执行器与功能面接触（`affordance_mechanics`）、重力支撑与流体（`gravity_support_fluid`）、高速刚体与手部运动学（`rigid_kinematics`）、镜面光影与风烟矢量场（`optics_field`）或唯一器物跨帧守恒（`state_conservation`），`animatic_prompt` 与 `prompt` 须显式写清三维朝向（功能面朝使用者、背侧站位观众侧仅见背壳）、具体接触面与唯一实体状态。
   - 高风险交互镜头可在 `Shot` 对象上声明可选结构化契约 `"physics": {"invariants": [...], "strict": true, "viewpoint_transform": "reorient_to_actor", "interactions": [{"actor": "...", "effector": "...", "object": "...", "active_surface": "...", "forbidden_surface": "..."}], "conservation": [...]}`（完整规范见[物理世界与空间一致性](physical_reality.md)）。

## 模型决策

Agent 依据[模型选择与验证](../models/audio_visual.md)复核摄影、角色与音画要求。先用 models audit 核对编译后的需求，再检查 estimate.decisions。模型硬条件不足时返回 Agent，禁止静默换模或复投。按阶段记录 model_choice 证据。
