#!/bin/bash
# trilobite-backup.sh — Trilobite 数据根备份
#
# 备份「不可再生」数据；跳过可重装/可重建的大目录。
# 所有 SQLite 库一律用 sqlite3 .backup 生成在线一致快照：
#   WAL 模式下直接 cp 数据库文件可能拿到写到一半的状态（历史上出过库损坏）。
#
# 用法:
#   scripts/trilobite-backup.sh               # 正常备份
#   scripts/trilobite-backup.sh --dry-run     # 只统计，不写盘
#   scripts/trilobite-backup.sh --no-cloud    # 跳过 iCloud 同步
#
# 退出码: 0 全部成功 / 1 存在失败项（详见日志）

set -uo pipefail

ROOT="${TRILOBITE_DATA_ROOT:-$HOME/.trilobite-dev}"
LOCAL_DEST="${TRILOBITE_BACKUP_DIR:-$HOME/TrilobiteBackups}"
ICLOUD_DEST="$HOME/Library/Mobile Documents/com~apple~CloudDocs/TrilobiteBackups"
KEEP_DAILY=7
KEEP_WEEKLY=4
KEEP_CLOUD=3

STAMP=$(date +%Y-%m-%d)
DOW=$(date +%u)          # 7 = 周日
LOG_DIR="$LOCAL_DEST/logs"
LOG_FILE="$LOG_DIR/backup.log"

DRY_RUN=0
NO_CLOUD=0
for arg in "$@"; do
  case "$arg" in
    --dry-run)  DRY_RUN=1 ;;
    --no-cloud) NO_CLOUD=1 ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

failures=0
log() {
  echo "$(date '+%Y-%m-%d %H:%M:%S') $*"
}

if [ ! -d "$ROOT" ]; then
  echo "数据根不存在: $ROOT" >&2
  exit 1
fi

if [ "$DRY_RUN" = "0" ]; then
  mkdir -p "$LOCAL_DEST/daily" "$LOCAL_DEST/weekly" "$LOG_DIR"
  chmod 700 "$LOCAL_DEST"
fi

STAGE=$(mktemp -d "${TMPDIR:-/tmp}/trilobite-backup.XXXXXX") || exit 1
cleanup() { rm -rf "$STAGE"; }
trap cleanup EXIT

log "=== 备份开始 root=$ROOT ===" | tee -a "$LOG_FILE" 2>/dev/null

# 复制一项；缺失不算失败
copy_item() {
  src="$1"
  dst="$2"
  if [ ! -e "$src" ]; then
    return 0
  fi
  if [ "$DRY_RUN" = "1" ]; then
    return 0
  fi
  cp -a "$src" "$dst" 2>/dev/null || {
    log "  WARN 复制失败: $src"
    failures=$((failures + 1))
  }
}

# ---------- 1. 目录类（白名单） ----------
for item in conversations memory mcp snn-learning trilobite-companion companion-variants voice; do
  copy_item "$ROOT/$item" "$STAGE/"
done

# ---------- 2. 顶层配置文件 ----------
for f in config.json self-guidance.md trusted-roots.json zim-library.json; do
  copy_item "$ROOT/$f" "$STAGE/"
done

# ---------- 3. projects 只取不可再生子目录 ----------
if [ "$DRY_RUN" = "0" ]; then
  mkdir -p "$STAGE/projects"
fi
for p in "$ROOT"/projects/*/; do
  [ -d "$p" ] || continue
  name=$(basename "$p")
  [ "$DRY_RUN" = "0" ] && mkdir -p "$STAGE/projects/$name"
  # retrieval 是向量索引（可重建）、scratch 是临时草稿区，均跳过
  for sub in databases history assets skills; do
    copy_item "$p/$sub" "$STAGE/projects/$name/"
  done
  copy_item "$p/databases.json" "$STAGE/projects/$name/"
done

# ---------- 4. SQLite 一致快照（覆盖第 1/3 步复制来的不一致副本） ----------
snapshot_db() {
  src="$1"
  dst="$2"
  if [ ! -f "$src" ]; then
    return 0
  fi
  if [ "$DRY_RUN" = "1" ]; then
    log "  [dry-run] 将快照 $(basename "$src") ($(du -h "$src" | awk '{print $1}'))"
    return 0
  fi
  mkdir -p "$(dirname "$dst")"
  if ! sqlite3 "$src" ".backup '$dst'" 2>>"$LOG_FILE"; then
    log "  WARN 数据库快照失败: $src"
    failures=$((failures + 1))
  fi
}

snapshot_db "$ROOT/trilobite.db" "$STAGE/trilobite.db"
snapshot_db "$ROOT/memory/events-v1/events.db" "$STAGE/memory/events-v1/events.db"

# ---------- 5. 完整性校验 ----------
check_db() {
  f="$1"
  [ -f "$f" ] || return 0
  result=$(sqlite3 "$f" "PRAGMA integrity_check;" 2>&1 | head -1)
  log "  integrity_check $(basename "$f"): $result"
  [ "$result" = "ok" ] || {
    log "  WARN 完整性校验未通过: $f"
    failures=$((failures + 1))
  }
}

if [ "$DRY_RUN" = "0" ]; then
  check_db "$STAGE/trilobite.db"
  check_db "$STAGE/memory/events-v1/events.db"

  # integrity_check 打开 WAL 模式的库会生成 -wal/-shm 旁路文件，
  # 打包前 checkpoint 并清掉，避免恢复时带上空的旁路文件
  for db in "$STAGE/trilobite.db" "$STAGE/memory/events-v1/events.db"; do
    [ -f "$db" ] || continue
    sqlite3 "$db" "PRAGMA wal_checkpoint(TRUNCATE);" >/dev/null 2>&1
  done
  find "$STAGE" -name '*-wal' -delete 2>/dev/null
  find "$STAGE" -name '*-shm' -delete 2>/dev/null
fi

# ---------- 6. 打包 ----------
TARBALL="$LOCAL_DEST/daily/trilobite-$STAMP.tar.gz"

if [ "$DRY_RUN" = "1" ]; then
  log "[dry-run] 暂存区体积: $(du -sh "$STAGE" | awk '{print $1}')"
  log "[dry-run] 目标: $TARBALL"
  log "[dry-run] 完成，未写盘"
  exit 0
fi

if tar czf "$TARBALL" -C "$STAGE" . 2>>"$LOG_FILE"; then
  log "  打包完成: $TARBALL"
else
  log "  ERROR 打包失败: $TARBALL"
  failures=$((failures + 1))
fi

# ---------- 7. manifest ----------
SHA=""
SIZE=0
if [ -f "$TARBALL" ]; then
  SHA=$(shasum -a 256 "$TARBALL" | awk '{print $1}')
  SIZE=$(stat -f%z "$TARBALL")
  MANIFEST="$LOCAL_DEST/manifest-$STAMP.json"
  cat > "$MANIFEST" <<EOF
{
  "stamp": "$STAMP",
  "created_at": "$(date -u '+%Y-%m-%dT%H:%M:%SZ')",
  "data_root": "$ROOT",
  "tarball": "$TARBALL",
  "sha256": "$SHA",
  "bytes": $SIZE,
  "failures": $failures,
  "contents": "conversations, memory, trilobite.db, projects/{databases,history,assets,skills}, config.json, self-guidance.md, trusted-roots.json, zim-library.json, mcp, snn-learning, trilobite-companion, companion-variants, voice"
}
EOF
  log "  sha256: $SHA"
  log "  体积: $(echo "$SIZE" | awk '{printf "%.1f MB", $1/1048576}')"
fi

# ---------- 8. 周备（周日那一次额外留档） ----------
if [ "$DOW" = "7" ] && [ -f "$TARBALL" ]; then
  cp -a "$TARBALL" "$LOCAL_DEST/weekly/" 2>/dev/null && log "  已归档周备"
fi

# ---------- 9. 轮转 ----------
prune() {
  dir="$1"
  keep="$2"
  ls -1t "$dir"/trilobite-*.tar.gz 2>/dev/null | tail -n +$((keep + 1)) | while read -r old; do
    rm -f "$old" && log "  轮转删除: $(basename "$old")"
  done
}
prune "$LOCAL_DEST/daily" "$KEEP_DAILY"
prune "$LOCAL_DEST/weekly" "$KEEP_WEEKLY"

# ---------- 10. iCloud 异机副本 ----------
if [ "$NO_CLOUD" = "0" ] && [ -f "$TARBALL" ]; then
  if [ -d "$(dirname "$ICLOUD_DEST")" ]; then
    mkdir -p "$ICLOUD_DEST" 2>/dev/null
    if cp -a "$TARBALL" "$ICLOUD_DEST/" 2>>"$LOG_FILE"; then
      log "  已复制到 iCloud: $ICLOUD_DEST"
      prune "$ICLOUD_DEST" "$KEEP_CLOUD"
    else
      log "  WARN iCloud 复制失败（本地备份不受影响）"
    fi
  else
    log "  WARN iCloud Drive 不可用，跳过云端副本"
  fi
fi

log "=== 备份结束 failures=$failures ==="
[ "$failures" -eq 0 ] && exit 0 || exit 1
