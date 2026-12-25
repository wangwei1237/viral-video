# 千禧年复古电视广告配音方案（Voice Design + 老电视滤波）

适用于 1999–2002 年中国电视购物、黄金档老广告、洗脑复古产品宣传等千禧年广告风短视频。相比普通系统 TTS，采用 `bl speech voice design` 定制专属高亢播音腔，并叠加轻度 FFmpeg 显像管电视喇叭滤波与侧链 BGM 混音，可显著还原千禧年电视神广告的喜剧张力与怀旧听感。

## 1. 优先复用已有定制音色

定制音色绑定在当前百炼账号与目标模型（`cosyvoice-v3.5-plus`）下。每次制作前先检查已有音色，避免重复创建：

```bash
bl speech voice list --prefix y2ktv
bl speech voice get --id <voice_id> --output json
```

- 返回 `status: "OK"` 即可直接用于合成；若切换账号、音色不存在或已删除，按第 2 步新建。

## 2. 新建千禧年电视广告男声（`bl speech voice design`）

```bash
bl speech voice design \
  --prompt "40岁中国男电视广告配音员，声线浑厚高亢、中气十足、字正腔圆，极具1999年央视黄金档和经典电视购物广告的激情澎湃感，重音极具爆发力与洗脑顿挫感，句尾亢奋上扬" \
  --preview-text "还在熬夜写代码，苦等模型转圈圈？百度文心五点五，重磅登场！全家齐点赞，用了都说好！" \
  --prefix y2ktv \
  --target-model cosyvoice-v3.5-plus \
  --format wav \
  --sample-rate 24000 \
  --out preview_y2k.wav \
  --output json
```

- 保存返回的 `output.voice_id`，并用 `bl speech voice get --id <voice_id>` 确认 `status == "OK"`。
- 试听 `preview_y2k.wav`，确认重音爆发力、尾音上扬和普通话咬字无异常后再批量合成。

## 3. 逐镜语音合成规范

```bash
bl speech synthesize \
  --model cosyvoice-v3.5-plus \
  --voice <voice_id> \
  --rate 1.15 \
  --format wav \
  --sample-rate 24000 \
  --text "<单镜旁白>" \
  --out <shot_id>.wav
```

- **模型必须匹配**：`--model` 必须与创建音色时的 `--target-model`（`cosyvoice-v3.5-plus`）完全一致。
- **语速与时长**：`--rate 1.15` 兼顾广告急促感与爆发力；30 秒广告建议拆为 8 镜、每镜 3–5 秒、每镜旁白 12–25 字，按实测时长微调镜头长度或对超长单句施加 ≤ 1.15x 的轻度 `atempo`。
- **防限流**：逐镜串行合成并间隔约 `0.5s`，避免触发 429 频控。
- **文案写法**：多用短句感叹与反问（痛点反问 → 重磅登场 → 核心数字冲击 → 老少实证 → 齐赞/反差收尾），中英混排时先试听关键术语发音（如 `Token`、`3D`、版本号）。
