#!/usr/bin/env python3
"""一次性迁移：把 en-US.json 中会因单复数出错的计数文案改写为复数语法。

只改下方显式列出的 key，其余内容保持原样（key 顺序、缩进、BOM）。
每条都断言必须命中，未命中即失败，避免静默漏改。

用法：
    python3 scripts/i18n-pluralize-en.py            # 执行改写
    python3 scripts/i18n-pluralize-en.py --check    # 只校验是否已全部改写
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TARGET = ROOT / "ui/src/i18n/locales/en-US.json"

REPLACEMENTS = {
    "pagination.total": "{total, plural, one {# item} other {# items}}",
    "workspace_fs.copied_cells": "Copied {count, plural, one {# cell} other {# cells}}",
    "commit.files": "{count, plural, one {# file} other {# files}}",
    "database.column_row_count": (
        "{columns, plural, one {# col} other {# cols}} · "
        "{rows, plural, one {# row} other {# rows}}"
    ),
    "database.count_summary": (
        "{tables, plural, one {# table} other {# tables}} · "
        "{rows, plural, one {# row} other {# rows}}"
    ),
    "database.delete_db_warning": (
        "⚠️ This cannot be undone. Deleting database “{{name}}” "
        "({tables, plural, one {# table} other {# tables}}, "
        "{rows, plural, one {# row} other {# rows}}) permanently removes all its data and structure."
    ),
    "database.sql_result": "{rows, plural, one {# row} other {# rows}} · {{ms}}ms",
    "database.import_success": "Imported {count, plural, one {# row} other {# rows}}.",
    "database.rows_summary": (
        "{total, plural, one {# row} other {# rows}} · {{selected}} selected"
    ),
    "database.per_page": "{count, plural, one {# row} other {# rows}} per page",
    "search.results": "{count, plural, one {# result} other {# results}}",
    "topbar.unsynced": "{n, plural, one {# commit} other {# commits}} to push",
    "topbar.sync_pending_commit": "{n, plural, one {# file} other {# files}} pending commit",
    "topbar.sync_pending_push": (
        "{n, plural, one {# commit} other {# commits}} to sync, click to push now"
    ),
    "sidebar.pending_files": "{n, plural, one {# file} other {# files}} to commit",
    "sidebar.tag_selected_count": "{n, plural, one {# tag} other {# tags}} selected",
    "gallery.count": "{n, plural, one {# note} other {# notes}}",
    "gallery.knowledge_article_count": "{count, plural, one {# article} other {# articles}}",
    "agent.rules.loaded": (
        "{count, plural, one {# source} other {# sources}} loaded · {{bytes}} B"
    ),
    "agent.grounding.facts": (
        "{count, plural, one {# observation} other {# observations}} provided"
    ),
    "agent.acard.claims_count": "{count, plural, one {# claim} other {# claims}}",
    "agent.acard.objections_count": (
        "{count, plural, one {# counterexample} other {# counterexamples}}"
    ),
    "agent.ctx.run_total": "This turn: {total, plural, one {# token} other {# tokens}}",
    "agent.diff.omitted_lines": "… {count, plural, one {# line} other {# lines}} omitted",
    "agent.diff.omitted_lines_after": ", {count, plural, one {# line} other {# lines}} omitted",
    "agent.artifacts.title": "{count, plural, one {# file} other {# files}} changed",
    "agent.artifacts.writes": "{count, plural, one {# write} other {# writes}}",
    "agent.process.failed": "{count, plural, one {# tool} other {# tools}} failed",
    "agent.timeline.remaining": "{count, plural, one {# message} other {# messages}} above",
    "git.files_pending": "{n, plural, one {# file} other {# files}} pending",
    "git.files_count": "{n, plural, one {# file} other {# files}}",
    "git.ahead_desc": (
        "Your local branch is ahead of origin/{{branch}} by "
        "{n, plural, one {# commit} other {# commits}}."
    ),
    "git.commits_ready": "{n, plural, one {# commit} other {# commits}} ready to push",
    "git.days_ago": "{n, plural, one {# day} other {# days}} ago",
    "settings.runtime.summary": "{{installed}} / {total, plural, one {# item} other {# items}} ready",
    "settings.skills.chars": "{count, plural, one {# char} other {# chars}}",
    "settings.git_section.sync_conflicts": (
        " (auto-resolved {n, plural, one {# conflict} other {# conflicts}})"
    ),
    "settings.knowledge.article_count": "{count, plural, one {# article} other {# articles}}",
    "settings.trash.confirm_empty": "Delete all {n, plural, one {# note} other {# notes}}?",
    "settings.trash.time_hours_ago": "{n, plural, one {# hour} other {# hours}} ago",
    "settings.trash.time_days_ago": "{n, plural, one {# day} other {# days}} ago",
    "settings.memory.long_term.near_limit": (
        "{count, plural, one {# char} other {# chars}} left, close to the limit"
    ),
    "settings.memory.events.retried": "Scheduled {count, plural, one {# retry} other {# retries}}",
    "project.context.sources_count": "{count, plural, one {# source} other {# sources}}",
    "companion.goals.cost_partial": (
        " (only {{measured}}/{total, plural, one {# run} other {# runs}} measured, rest unsettled)"
    ),
    "companion.voice_history.turns": "{count, plural, one {# turn} other {# turns}}",
}


def flatten(node, prefix=""):
    for key, value in node.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            yield from flatten(value, path)
        else:
            yield path, value


def main() -> int:
    check_only = "--check" in sys.argv
    data = json.loads(TARGET.read_text(encoding="utf-8-sig"))
    current = dict(flatten(data))

    missing = [k for k in REPLACEMENTS if k not in current]
    if missing:
        print(f"FAIL 缺少 key: {missing}")
        return 1

    if check_only:
        bad = [k for k, v in REPLACEMENTS.items() if current[k] != v]
        if bad:
            print(f"FAIL 未改写: {bad}")
            return 1
        print(f"OK 全部 {len(REPLACEMENTS)} 条已改写")
        return 0

    changed = 0

    def walk(node, prefix=""):
        nonlocal changed
        for key, value in node.items():
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                walk(value, path)
            elif isinstance(value, str) and path in REPLACEMENTS:
                if value != REPLACEMENTS[path]:
                    node[key] = REPLACEMENTS[path]
                    changed += 1

    walk(data)
    TARGET.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8-sig")
    print(f"OK 改写 {changed} 条 -> {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
