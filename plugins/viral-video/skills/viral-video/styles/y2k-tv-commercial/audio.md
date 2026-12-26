# 千禧年复古电视广告配音与声学混音规范

适用于 1999–2002 年电视购物、黄金档老广告、复古产品宣传等千禧年广告风短片。本文件定义声音表演、通过主技能统一 `run speech` 服务合成干声、CRT 老电视喇叭滤波以及侧链 BGM 混音的完整工艺。

## 1. 声音设定与试配原则

以中气十足、字正腔圆、句尾亢奋上扬的普通话广告播音男声（或高亲和力双人搭档播音）为基调。可在用户配置目录 `preferences.json` 的 `voices.y2k-tv-commercial` 中预设已授权的专属播音 `voice`、`model` 与 `rate`，或按单次请求显式传入。

正式批量合成前，先用 `"$R" "$P" preview speech req.json`（或在 `voice` 阶段就绪后用 `"$R" "$P" run speech req.json`）试录一句代表性口号，实测时长与咬字清晰度：

```json
{
  "text": "还在熬夜调参数，苦等渲染转圈圈？全新桌面超算，重磅登场！",
  "voice": "longanyang",
  "rate": 1.15,
  "output": "/绝对路径/preview_y2k.wav"
}
```

## 2. 逐镜语音合成与文案节奏纪律

- **统一入口与复用登记**：所有旁白统一通过 `"$R" "$P" run speech 请求文件.json` 生成，确保调用记录落入项目 `logs/model_calls.jsonl`；经下方老电视滤波处理后的逐镜定稿音轨登记至 `episode-001/audio_plan.json` 的 `voices` 字段，防止 `stitch` 阶段重复合成。
- **语速与时长**：`rate: 1.15` 兼顾广告急促感与爆发力；30 秒广告建议拆为 8 镜、每镜 3–5 秒、每镜旁白 12–25 字，按实测时长微调镜头长度或对略长单句施加 ≤1.15x 的轻度 `atempo`。
- **文案结构**：多用短句感叹与反问（痛点反问 → 重磅揭晓 → 核心数字冲击 → 场景实证 → 口号定格），中英混排时先试听关键术语发音（如 `Token`、`3D`、版本号），给揭晓重音前留 0.15–0.25 秒呼吸停顿。

## 3. 老电视小喇叭声学滤波（FFmpeg）

对每镜干声先去首尾冗余静音，再切掉超低频和现代极高频、轻提 1.85 kHz 人声中频并做动态压缩，还原世纪之交 CRT 电视机扬声器质感：

```bash
ffmpeg -y -i raw.wav \
  -af "silenceremove=start_periods=1:start_silence=0.03:start_threshold=-45dB,highpass=f=220,lowpass=f=5400,equalizer=f=1850:width_type=q:width=1.2:g=4.5,acompressor=threshold=-18dB:ratio=4:attack=5:release=60,alimiter=limit=0.92,aresample=48000" \
  -ac 2 -ar 48000 retro_tv.wav
```

- 需要更重年代广播感时可将 `lowpass` 调至 `4500`、1.85 kHz 增益提至 `5.5`；需要更清亮现代听感时将 `lowpass` 放宽至 `6500`、增益降至 `3.0`。

## 4. 复古广告 BGM 侧链压低与响度校准

1. **配乐选型**：优先使用 124–132 BPM 大调、欢快复古合成器铜管/FM 钟音 + 四四拍鼓点的授权或原创配乐。
2. **侧链压低（Sidechain Ducking）**：让高亢播音始终压过鼓点，句间停顿自然抬起 BGM 氛围：

```bash
ffmpeg -y -i narration_retro_tv.wav -i bgm.wav \
  -filter_complex "[0:a]aresample=48000,asplit=2[vo_main][vo_sc];[1:a]aresample=48000,atrim=0:<TOTAL_DUR>,afade=t=in:st=0:d=0.15,afade=t=out:st=<FADE_OUT_ST>:d=1.2,volume=0.28[bgm_pre];[bgm_pre][vo_sc]sidechaincompress=threshold=0.03:ratio=4:attack=15:release=220:makeup=1[bgm_duck];[vo_main][bgm_duck]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[mix]" \
  -map "[mix]" -c:a pcm_s16le -ar 48000 mixed.wav
```

3. **两遍 EBU R128 响度校准**：使用 `loudnorm=I=-15:TP=-1.5:LRA=11`（先测量再 `linear=true` 二遍渲染），导出 `AAC 48kHz 192kbps`，确保成片稳定落在 `-14` 至 `-16 LUFS`、真峰值不超过 `-1 dBTP`，最后按 `references/production.md` 回填统一时间轴。
