#!/bin/bash
# trilobite-restore.sh — 从备份包恢复到指定目录
#
# 用法:
#   scripts/trilobite-restore.sh <备份包.tar.gz> <目标目录>
#
# 设计上不直接写回 ~/.trilobite-dev：
#   恢复到临时目录 → 校验 integrity_check 与行数 → 人工确认后替换，
#   避免一次误操作覆盖掉现有数据。

set -uo pipefail

if [ $# -lt 2 ]; then
  echo "用法: $0 <备份包.tar.gz> <目标目录>" >&2
  exit 2
fi

TARBALL="$1"
TARGET="$2"

if [ ! -f "$TARBALL" ]; then
  echo "备份包不存在: $TARBALL" >&2
  exit 1
fi

if [ -e "$TARGET" ] && [ -n "$(ls -A "$TARGET" 2>/dev/null)" ]; then
  echo "目标目录非空，拒绝覆盖: $TARGET" >&2
  echo "请换一个空目录，或先手动清理。" >&2
  exit 1
fi

echo "=== 1. 校验 sha256 ==="
# 若同目录存在同名 manifest，则比对；否则只报告实际值
BASENAME=$(basename "$TARBALL")
STAMP=$(echo "$BASENAME" | sed -n 's/^trilobite-\(.*\)\.tar\.gz$/\1/p')
MANIFEST="$(dirname "$TARBALL")/../manifest-$STAMP.json"
ACTUAL=$(shasum -a 256 "$TARBALL" | awk '{print $1}')
echo "实际 sha256: $ACTUAL"
if [ -f "$MANIFEST" ]; then
  EXPECTED=$(sed -n 's/.*"sha256": *"\([a-f0-9]*\)".*/\1/p' "$MANIFEST" | head -1)
  if [ -n "$EXPECTED" ]; then
    echo "记录 sha256: $EXPECTED"
    if [ "$ACTUAL" != "$EXPECTED" ]; then
      echo "校验失败：备份包与 manifest 不一致，中止。" >&2
      exit 1
    fi
    echo "校验通过"
  fi
else
  echo "未找到 manifest（$MANIFEST），仅报告实际值"
fi

echo
echo "=== 2. 解包到 $TARGET ==="
mkdir -p "$TARGET"
if ! tar xzf "$TARBALL" -C "$TARGET"; then
  echo "解包失败" >&2
  exit 1
fi
echo "解包完成"

echo
echo "=== 3. 数据库完整性校验与行数 ==="
check() {
  db="$1"
  label="$2"
  [ -f "$db" ] || { echo "  $label: 缺失"; return; }
  ic=$(sqlite3 "$db" "PRAGMA integrity_check;" 2>&1 | head -1)
  echo "  $label: integrity=$ic"
  case "$label" in
    trilobite.db)
      tables=$(sqlite3 "$db" "SELECT count(*) FROM sqlite_master WHERE type='table';" 2>/dev/null)
      reqs=$(sqlite3 "$db" "SELECT count(*) FROM requirements;" 2>/dev/null)
      tasks=$(sqlite3 "$db" "SELECT count(*) FROM tasks;" 2>/dev/null)
      echo "    表数量: ${tables:-?} / 需求: ${reqs:-?} / 任务: ${tasks:-?}"
      ;;
    events.db)
      rows=$(sqlite3 "$db" "SELECT count(*) FROM memory_events;" 2>/dev/null)
      echo "    记忆事件行数: ${rows:-?}"
      ;;
  esac
}

check "$TARGET/trilobite.db" "trilobite.db"
check "$TARGET/memory/events-v1/events.db" "events.db"

echo
echo "=== 4. 关键内容清点 ==="
[ -d "$TARGET/conversations" ] && echo "  对话文件: $(ls "$TARGET/conversations" | wc -l | tr -d ' ') 个"
[ -d "$TARGET/memory/daily" ] && echo "  记忆日归档: $(ls "$TARGET/memory/daily" | wc -l | tr -d ' ') 个"
[ -d "$TARGET/projects" ] && echo "  项目目录: $(ls "$TARGET/projects" | wc -l | tr -d ' ') 个"
[ -f "$TARGET/config.json" ] && echo "  config.json: 存在"

echo
echo "=== 恢复完成 ==="
echo "确认无误后，把它替换回 ~/.trilobite-dev（替换前请先停掉 Trilobite 应用）。"
