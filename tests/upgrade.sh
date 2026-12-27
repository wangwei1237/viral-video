#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" VIRAL_HOME="$tmp/external" GIT_CONFIG_NOSYSTEM=1 PIP_NO_INDEX=1
mkdir -p "$HOME" "$tmp/bin"
echo 'echo touched >> "$HOME/calls"; exit 1' > "$tmp/bin/stub"
sed -i.bak '1i\
#!/bin/sh
' "$tmp/bin/stub"
chmod +x "$tmp/bin/stub"
for name in bl openai ffmpeg ffprobe brew npm node; do ln -s stub "$tmp/bin/$name"; done
export PATH="$tmp/bin:$PATH"
git init -q -b main "$tmp/upstream"
cp -R tools plugins install.sh "$tmp/upstream/"
cd "$tmp/upstream"
git add .
git -c user.email=test@example.org -c user.name=test commit -qm initial
git clone -q . "$tmp/client"
cd "$tmp/client"

# 1. Default install MUST check dependencies first and abort when required deps fail (writing zero skill files)
if ./install.sh install --agent codex > /dev/null 2>&1; then
  echo 'Expected default install to fail when ffmpeg/libass is broken' >&2
  exit 1
fi
test ! -d "$HOME/.agents/skills/viral-video"
test -f "$HOME/calls"
rm -rf "$HOME/calls" "$VIRAL_HOME"

# 2. Explicit --skip-deps installs skill for offline/stubbed testing; upgrade stays strictly skill-only
./install.sh install --agent codex --skip-deps > /dev/null
test -f "$HOME/calls"
rm "$HOME/calls"
echo 'new release' >> "$tmp/upstream/plugins/viral-video/skills/viral-video/SKILL.md"
git -C "$tmp/upstream" -c user.email=test@example.org -c user.name=test commit -qam next
./install.sh upgrade
grep -q 'new release' "$HOME/.agents/skills/viral-video/SKILL.md"
test ! -d "$HOME/.claude"
test ! -d "$HOME/.gemini"
test ! -e "$VIRAL_HOME/venv"
if ./install.sh upgrade --with-deps 2>/dev/null; then exit 1; fi
if ./install.sh upgrade --skip-deps 2>/dev/null; then exit 1; fi
env -u VIRAL_ACTION python3 -B tools/manage.py install --with-deps
test ! -e "$VIRAL_HOME/venv"
test ! -e "$HOME/calls"
echo 'Skill-only upgrade & pre-install dependency gate passed'
