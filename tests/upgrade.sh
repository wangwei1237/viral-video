#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" VIRAL_HOME="$tmp/external" GIT_CONFIG_NOSYSTEM=1
mkdir -p "$HOME" "$VIRAL_HOME/spark-video/scripts" "$tmp/bin"
echo 'echo touched >> "$HOME/calls"; exit 1' > "$tmp/bin/stub"
sed -i.bak '1i\
#!/bin/sh
' "$tmp/bin/stub"
chmod +x "$tmp/bin/stub"
for name in bl openai ffmpeg ffprobe uv brew npm node; do ln -s stub "$tmp/bin/$name"; done
cp "$tmp/bin/stub" "$VIRAL_HOME/spark-video/scripts/doctor.sh"
export PATH="$tmp/bin:$PATH"
git init -q -b main "$tmp/upstream"
cp -R tools plugins install.sh "$tmp/upstream/"
cd "$tmp/upstream"
git add .
git -c user.email=test@example.org -c user.name=test commit -qm initial
git clone -q . "$tmp/client"
cd "$tmp/client"
./install.sh install --agent codex > /dev/null
test -f "$HOME/calls"
rm "$HOME/calls"
echo 'new release' >> "$tmp/upstream/plugins/viral-video/skills/viral-video/SKILL.md"
git -C "$tmp/upstream" -c user.email=test@example.org -c user.name=test commit -qam next
./install.sh upgrade
grep -q 'new release' "$HOME/.agents/skills/viral-video/SKILL.md"
test ! -d "$HOME/.claude"
test ! -d "$HOME/.gemini"
test ! -e "$VIRAL_HOME/venv"
if ./install.sh upgrade --with-deps; then exit 1; fi
env -u VIRAL_ACTION python3 -B tools/manage.py install --with-deps
test ! -e "$VIRAL_HOME/venv"
test ! -e "$HOME/calls"
echo 'Skill-only upgrade passed'
