# Third-Party Notices and Attribution

`viral-video` is an independent, self-contained video production skill and plugin runtime. No external skill installation is required.

## Bundled Third-Party Software

This distribution bundles the following third-party open-source component for offline rendering in `viewer.html`:

- **marked** (v15.0.12)
  - Path: `viral_video/presentation/vendor/marked.min.js`
  - Copyright (c) 2011-2025, Christopher Jeffrey
  - License: MIT License
  - Upstream: https://github.com/markedjs/marked

## External Runtime Dependencies (Not Bundled)

The skill invokes external local tools and optional model provider CLIs installed separately in the user's environment (such as Python 3.10+, Pillow, FFmpeg/FFprobe with `libass`, optional Node.js, Chrome/Chromium, `bl`, `openai`, `mmx`, and `arkcli`). Those tools are not bundled in this repository and remain subject to their respective upstream licenses and terms of service.
