# 千禧年广告配音与混音

以热情、有停顿、咬字有力的普通话广告男声为起点。按选题调整音色，重读品牌、数字和反问，给揭晓留停顿。先试录一句并核对实际时长。通过 run speech 请求文件.json 使用选定服务，在 audio_plan.json 登记处理后的逐镜音轨。选择百炼定制音色时再读 ../../references/y2k-voice-adapter.md，复用已授权音色。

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
