# 物理世界与空间一致性保障机制（Physical Reality & World-Model QA）

生成式图像与视频模型本质上是**二维投影先验拟合器**，缺乏内生的三维刚体几何、坐标旋转、接触力学与对象守恒世界模型。同时，审片时的**全幅中低分辨率抽检**容易被整体氛围掩盖局部精细交互违例（例如乐手站在键盘后方但琴键 180° 朝向观众、手指悬空按背板旋钮、液体穿盖流出、刚性器物橡胶弯曲或唯一道具分身成两份）。

本机制将具体道具/动作缺陷抽象为 **6 大正交物理世界不变量家族（Orthogonal Physical Invariant Families）**，通过「声明式规则引擎 + 多信号风险画像 + 零成本原生高清视觉探针 + 证据绑定门禁 + 复盘规则沉淀飞轮」形成可持续演进的质量保障闭环。

---

## 一、六大正交物理世界不变量家族（`config/physics_rules.json`）

系统内置规则库 `config/physics_rules.json`（受 `config/physics_schema.json` 严格校验）支持与用户全局层 `$VIRAL_CONFIG_DIR/physics_rules.json`、项目覆盖层 `projects/<P>/physics_rules.json` 三层自动合并：

| 家族 ID | 物理定律本质 | 典型高发违例模式（Failure Archetypes） | 一票否决轴 |
|---|---|---|---|
| `frame_transform` | **三维空间坐标变换与参考先验解耦**：二维参考图仅定义固有外观材质，置入镜头须按机位与角色站位做三维旋转投影 | 180° 目录视角倒置（如人物站立琴后但黑白琴键/屏幕朝向镜头）、空镜场景底图预置的反向物体渗入 | `physics ≤ 5` |
| `affordance_mechanics` | **功能可供性与执行器接触力学**：手、指、脚、嘴或工具末端必须零间隙、零穿模地作用在有效功能操作面上 | 按压背壳/装饰旋钮代替琴键/指板、悬空敲空气、刀背切物、手部穿模 | `physics ≤ 5` |
| `gravity_support_fluid` | **重力场、支撑反力与流体/柔性体动力学**：受重力实体通过支撑面传载；自由液体仅从敞开出口向下流动 | 半蹲悬空坐姿、脚底滑步（Moonwalking）、未开盖茶壶穿壁出水、反重力液流 | `physics ≤ 5` |
| `rigid_kinematics` | **刚体几何守恒与解剖运动学极限**：刚性器物保持直线度与长度恒定；人体骨骼关节极限与五指计数全程守恒 | 高速挥动中吉他琴颈/鼓槌/刀剑像橡胶一样弯曲变长、六指/多手闪现、关节反向折曲 | `proportion ≤ 5` |
| `optics_field` | **光学几何与环境矢量场一致性**：同一空间的主光阴影、镜面/水面反射以及风烟雨矢量场保持单一物理方向 | 铜镜/水面中映出与姿态矛盾的正面脸、同场人物衣袍与烟雾逆向对吹、多方向打架阴影 | `physics ≤ 5` |
| `state_conservation` | **物质守恒、对象永存与因果时序**：唯一实体不凭空分身或消失，不可逆状态跨镜守恒，受迫反应绝不早于施力接触 | 拔起麦克风后支架上仍留克隆麦克风、破碎器物下帧自动复原、未碰触对方先弹飞 | `logic ≤ 5` |

---

## 二、三库物理先验与分镜物理契约（Authoring Contracts）

### 1. 三库资产物理先验（`prop.md` / `set.md` YAML Frontmatter）

为非对称器物或内嵌固定陈设的空镜补充结构化先验后，编译、静态预演与视频提示词组装会自动将其注入参考图映射表，强制模型执行「2D 外观先验 → 3D 场景坐标变换」：

```markdown
---
name: "双层红色合成器键盘-舞台态"
reference_viewpoint: "正面斜 45 度展示黑白琴键的产品参考视角"
interaction_surface: "上下两排黑白琴键与近身侧控制区（必须朝向演奏者身前）"
back_surface: "平整深红色金属背壳与支架横梁（乐手站立琴后时朝向观众镜头）"
orientation_rule: "严禁直接复制参考图视角导致黑白琴键朝向观众而乐手按背板"
grip: "双手十指自然弯曲准确按压在黑白琴键键面上"
rigid_parts: "红色金属琴身外框与 X 型金属立架保持笔直刚性"
---
```

对于场景 `set.md`，如空镜底图已画入可交互陈设，可声明 `embedded_objects: "画面右侧预置红色合成器键盘与舞台中央立式麦架"`，提醒生成与审片防止底图残留引发朝向冲突或双实例克隆。

### 2. 分镜可选结构化物理契约（`Shot.physics`）

除由多信号画像器自动推断（结合图结构信号 `actor_with_prop`、`multi_reference_collision`、`chain_continuity`、`shared_prop_across_shots`、`multi_actor_interaction` 与语义触发器）外，高风险交互镜头可在 `scenes/scene-NN.json` 显式声明 `physics` 字段：

```json
"physics": {
  "invariants": ["frame_transform", "affordance_mechanics", "state_conservation"],
  "strict": true,
  "viewpoint_transform": "reorient_to_actor",
  "interactions": [
    {
      "actor": "吕芳",
      "effector": "双手十指",
      "object": "双层红色合成器键盘-舞台态",
      "active_surface": "朝向吕芳身前的上下排黑白琴键",
      "forbidden_surface": "朝向观众外侧的红色背壳与顶部装饰旋钮"
    }
  ],
  "conservation": [
    "舞台上仅存在唯一一台双层红色合成器键盘，不得因空镜底图叠加出现第二台残影"
  ]
}
```

- `viewpoint_transform` 可选值：`"canonical"`、`"reorient_to_actor"`（旋转使功能面朝角色）、`"occlude_functional_face"`（角色站立器物后正对镜头，观众侧仅露非功能背壳）。
- 当 `"strict": true` 时，`review` 阶段门禁强制校验 SHA-256 绑定的五相高清物理探针报告与逐不变量独立观察记录（与 `sync-preview` 音频同步契约对称）。

---

## 三、零 API 成本高清视觉物理探针（`physics profile` & `physics probe`）

全幅缩略图与单帧抽检无法可靠暴露手指接触错位、刚体橡胶弯曲、滑步和双实例分身。使用内置零 API 成本探针（纯本地 FFmpeg + Pillow）：

```bash
# 1. 查看三层合并后的物理不变量规则库与历史故障原型
"$R" "$P" physics rules

# 2. 对全集分镜（或单镜）做多信号物理风险画像与契约缺口预检
"$R" "$P" physics profile
"$R" "$P" physics profile --shot S01-004

# 3. 为激活物理不变量的镜头生成原生分辨率高清诊断图（落盘于 episode-NNN/physics_reports/）
"$R" "$P" physics probe
"$R" "$P" physics probe --shot S01-004
```

`physics probe` 按可用素材输出以下视觉证据：
1. **静态预演 2× 局部放大探针（`<ID>_animatic_probe.png`）**：左侧保留完整构图并用框线标出三处交互带，右侧并排输出上/中/下三块 **1:1 原生像素 2× 放大裁切图**，一眼看清非对称物体正反面与手部接触点。
2. **动态成片五相时间条带（`<ID>_video_probe.png`）**：在镜头 `0% / 25% / 50% / 75% / 95%` 五个相位抽取原生分辨率帧横向拼接，专门暴露刚体弯曲变形、手指敲空气、滑步悬空、克隆残影与因果抢跑。

3. **连续采样视频（`<ID>_samples.mp4`）**。每个规则族可设整数 `video_min_fps`（3–30，默认 3），取激活规则中的最高值。报告的 `samples` 记录帧数、帧率和文件摘要。低帧率素材可能出现重复帧，快速动作还需逐帧查看原片。

严格镜头必须至少激活一项规则。没有自动命中时，在 `physics.invariants` 声明需要检查的规则族。运行 `compile` 生成整集 `physics_plan.json`。规则发生变化后先重新编译，按新计划复查受影响镜头。旧版仅绑定图片的评估需要重新取证。

当镜头开启 `physics.strict: true` 时，Agent 查看原片、五相条带和连续采样视频后将逐项观察写入 `episode-NNN/physics_reports/<ID>.assessment.json`（绑定当前 `probe_sha256` 和 `evidence_sha256`，观察键与报告 `required_fields` 一致，各激活不变量观察描述须具体且互不雷同，`verdict` 为 `"PASS"`），方可放行 `finish review`：

```json
{
  "evidence_sha256": "<读取同一报告中的 evidence_sha256>",
  "probe_sha256": "<读取 physics_reports/S01-004.json 中的 video_probe_sha256>",
  "verdict": "PASS",
  "observations": {
    "frame_transform": "五相条带 P1-P5 中红色合成器黑白琴键始终朝向吕芳内侧，面向镜头外侧为平整红背壳，无 180 度翻转",
    "affordance_mechanics": "吕芳双手十指在 P1-P5 全程贴合按压上下排黑白琴键键面，未触碰背板或顶部旋钮",
    "state_conservation": "全场仅有一台双层红键盘与空镜位置融合一致，无底图重影或双实例克隆"
  }
}
```

---

## 四、可持续演进闭环：故障复盘与规则沉淀飞轮（Evolution Flywheel）

任何一次审片或用户反馈发现新的物理违例，不再只靠一次性重绘修补单镜，而是按 **三步演进飞轮** 转化为永久系统免疫力：

1. **归类定性（Classify）**：判定该违例属于 6 大物理不变量家族中的哪一类，提炼出**脱离具体剧情名词的通用物理根因**（例如“半透明屏风后剪影与真人朝向相反”归入 `optics_field`；“挑扁担时竹竿无负重弯曲而两桶悬空”归入 `gravity_support_fluid`）。
2. **规则沉淀（Encode via `physics record-case`）**：将症状、根因、预防策略与可选语义触发正则写入项目规则层（或加 `--global` 沉淀至本机全局 `$VIRAL_CONFIG_DIR/physics_rules.json`；跨项目通用原型亦可合入仓库 `config/physics_rules.json`）：
   ```bash
   "$R" "$P" physics record-case \
     --family optics_field \
     --id screen_silhouette_pose_mismatch \
     --symptom "半透明屏风或窗纸投射的人物剪影朝向与角色真实站姿左右相反" \
     --root-cause "生成模型将屏风剪影当作独立正面人物肖像先验绘制，忽略透射光投影几何" \
     --prevention "明示背光位置与透射投影方向，要求屏风剪影轮廓与前景/后景人物肢体姿态严格同向对齐" \
     --trigger "屏风|窗纸|剪影|silhouette" \
     --global
   ```
3. **即时生效与回归锁定（Verify）**：沉淀后立即运行 `"$R" "$P" physics profile`，新触发器将自动激活对应家族的编译预检、提示词护栏、`physics probe` 抽检与 `world_physics` 门禁证据要求，实现「解决一个具体问题 → 免疫一类物理故障」。
