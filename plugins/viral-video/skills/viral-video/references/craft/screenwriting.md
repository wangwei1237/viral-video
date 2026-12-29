# 剧本与分场写作规范（Screenwriting Craft & Schema）

本文仅定义剧本创作工艺与 `scenes/scene-NN.md` 数据契约，不含任何命令行调用。

## 一、世界观与母题锚点（`lore.md`）

项目根目录 `projects/<P>/lore.md` 使用 YAML Front-Matter + 正文定义全片统一的视觉与世界规则：

- `title`：项目标题。
- `mood_anchor`：一句话视觉基调锚点（控制在 60 字以内，编译镜头提示词时自动注入每镜 `Style` 行，确保全片影调一致）。
- `visual_style` / `camera_language` / `palette`：整体美术风格、摄影机语言与主色调。摄影语言只写全片原则，如“平视观察，重要操作保留双手”。在场景稿标明触发动作、下一条可见信息和反应时机，供[镜组设计](camera/shot_sequence.md)使用。
- `forbidden`：全片严禁出现的视觉元素或违禁意象。

## 二、分场剧本文件（`episode-NNN/scenes/scene-NN.md`）

每场戏对应一个两位编号文件（`scene-01.md`、`scene-02.md`……），编译时自动按序合并为 `script.md`。根据底层制作模式（`production_mode`）采用对应结构：

### 1. `drama` 模式（表演与原生对白驱动）

```markdown
## Scene 1 — <地点> (<时间/光态>)

**Characters**: <出场角色名，须与 cast.json 完全一致>
**Pacing**: <外在情节节奏> (external) + <内在情绪节奏> (internal)
**Estimated duration**: 15s
**Backstory**: <一句话前情：角色带着什么目标或情绪入场>

**Plot**:
<2–4 句摄影机可见的具象动作与冲突推进，不写无法拍出的抽象心理描写。>

**Dialogue**:
- <角色A>: "<台词原文>"
- <角色B>: "<台词原文>"
```

### 2. `narration` 模式（旁白节拍与画面混编）

将一场戏拆为连续节拍（Beats），每个节拍对应后续分镜中的一镜（旁白镜或现场对白镜）：

```markdown
## Scene 1 — <地点> (<时间/光态>)

**Type**: narration
**Characters**: <本场任意节拍涉及的具名角色>
**Estimated duration**: 16s
**Backstory**: <一句话前情>

**Beats**:
1. **Narration**: "<单句旁白，建议 ≤ 2 句、≤ 40 汉字，便于短镜音画精准贴合>"
   **Visual**: <可拍摄的具体画面动作与建议时长，如 4s>
2. **Dialogue**:
   - <角色A>: "<现场原声台词>"
   **Visual**: <人物动作与反应，建议时长 6–10s>
```

## 三、核心创作纪律

1. **具名角色与道具一致性**：凡有台词或跨镜复现的角色必须登记在 `cast.json`；关键剧情道具以固定专名首次点出并登记在 `props.json`。
2. **首次出场锚定年龄层**：角色首次登场时点明视觉年龄（如“28 岁的林默”），避免跨镜头生成时出现年龄漂移。
3. **只写变化，不重复静态设定**：角色的常态五官与基础服装已由三库参考图锁定；剧本正文仅在服饰或状态因剧情发生改变时才写出变化。
4. **用户原话保留**：用户明确指定的金句、台词、核心数据或卖点原样保留，不得擅自篡改事实语义。
