#!/usr/bin/env bash
# 发布到线上：自动探测 node 与 publish.js（工作区副本优先，不依赖 skill 目录是否存在）
# 用法：./publish.sh [目录]     默认 /root/.site_publish
set -uo pipefail

DIR="${1:-/root/.site_publish}"

# 1) 找 node：PATH 里没有就扫 nvm / 常见路径（自动化沙箱非交互 shell 常不加载 nvm）
NODE="$(command -v node 2>/dev/null || true)"
if [ -z "$NODE" ]; then
  for c in /root/.nvm/versions/node/*/bin/node /usr/local/bin/node /usr/bin/node; do
    [ -x "$c" ] && NODE="$c" && break
  done
fi
if [ -z "$NODE" ]; then
  echo "PUB_ERR 未找到 node 可执行文件"
  exit 11
fi

# 2) 找 publish.js：工作区副本优先
JS=""
for p in /workspace/livermore/tools/publish.js /root/.codebuddy/skills/sites/scripts/publish.js; do
  [ -f "$p" ] && JS="$p" && break
done
if [ -z "$JS" ]; then
  echo "PUB_ERR 未找到 publish.js"
  exit 12
fi

if [ ! -d "$DIR" ]; then
  echo "PUB_ERR 发布目录不存在：$DIR"
  exit 13
fi

echo "publish: node=$NODE"
echo "publish: js=$JS dir=$DIR"
"$NODE" "$JS" --dir "$DIR" --language static
rc=$?
if [ $rc -ne 0 ]; then
  echo "PUB_ERR publish.js 退出码 $rc"
fi
exit $rc
