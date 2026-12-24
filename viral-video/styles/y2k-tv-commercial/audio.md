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

## 4. 老电视小喇叭声学滤波（FFmpeg）

对每镜干声先去首尾冗余静音，再切掉超低频和现代极高频、轻提 1.85 kHz 人声中频并做动态压缩，即可呈现 2000 年 CRT 电视播音质感：

```bash
ffmpeg -y -i raw.wav \
  -af "silenceremove=start_periods=1:start_silence=0.03:start_threshold=-45dB,highpass=f=220,lowpass=f=5400,equalizer=f=1850:width_type=q:width=1.2:g=4.5,acompressor=threshold=-18dB:ratio=4:attack=5:release=60,alimiter=limit=0.92,aresample=48000" \
  -ac 2 -ar 48000 retro_tv.wav
```

- 想要更复古/广播感更重时，可将 `lowpass` 降至 `4500`、1.85 kHz 增益提至 `5.5`；想要更清晰现代感时将 `lowpass` 放宽至 `6500`、增益降至 `3.0`。

## 5. 复古广告 BGM 侧链混音与响度校准

1. **配乐风格**：优先使用 124–132 BPM 大调、欢快复古合成器铜管/FM 钟音 + 四四拍鼓点的授权或原创配乐。
2. **侧链压低（Sidechain Ducking）**：让高亢人声始终压过欢快鼓点，句间停顿自然抬起 BGM 氛围：

```bash
ffmpeg -y -i narration_retro_tv.wav -i bgm.wav \
  -filter_complex "[0:a]aresample=48000,asplit=2[vo_main][vo_sc];[1:a]aresample=48000,atrim=0:<TOTAL_DUR>,afade=t=in:st=0:d=0.15,afade=t=out:st=<FADE_OUT_ST>:d=1.2,volume=0.28[bgm_pre];[bgm_pre][vo_sc]sidechaincompress=threshold=0.03:ratio=4:attack=15:release=220:makeup=1[bgm_duck];[vo_main][bgm_duck]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[mix]" \
  -map "[mix]" -c:a pcm_s16le -ar 48000 mixed.wav
```

3. **两遍 EBU R128 响度校准**：使用 `loudnorm=I=-15:TP=-1.5:LRA=11`（先测量再 `linear=true` 二遍渲染），导出 `AAC 48kHz 192kbps`，确保成片稳定落在 `-14` 至 `-16 LUFS`、真峰值不超过 `-1 dBTP`。按主技能 references/production.md 回填统一时间轴。
