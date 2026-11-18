#!/usr/bin/env python3
"""把 scripts/i18n-batches/*.json 里的译文合并进对应语言包。

批次文件格式：
    {"es-ES": {"topbar.search": "Buscar", ...}, "fr-FR": {...}}

设计取舍：
- key 必须已存在于语言包，拼错直接报错而不是静默新增，避免结构漂移；
- 先合并所有批次再一次性写盘，避免同一文件反复读写；
- 打印每个语言的实际应用条数，便于核对本批是否漏项。

用法：
    python3 scripts/i18n-apply-batch.py           # 应用全部批次
    python3 scripts/i18n-apply-batch.py --check   # 只校验路径是否存在，不写盘
"""

from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LOCALES = ROOT / "ui" / "src" / "i18n" / "locales"
BATCHES = ROOT / "scripts" / "i18n-batches"


def set_path(data: dict, path: str, value: str) -> bool:
    parts = path.split(".")
    cur = data
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            return False
        cur = nxt
    if parts[-1] not in cur:
        return False
    cur[parts[-1]] = value
    return True


def normalize(payload: dict, name: str) -> dict[str, dict[str, str]] | None:
    """把两种批次格式统一成 {locale: {path: value}}。

    紧凑格式（推荐，key 只写一次）：
        {"keys": ["a.b", "c.d"], "es-ES": ["...", "..."], ...}
    旧格式：
        {"es-ES": {"a.b": "...", ...}, ...}
    """
    keys = payload.get("keys")
    if isinstance(keys, list):
        out: dict[str, dict[str, str]] = {}
        for locale, values in payload.items():
            if locale == "keys":
                continue
            if not isinstance(values, list) or len(values) != len(keys):
                print(f"[FAIL] {name}: {locale} 值数组长度与 keys({len(keys)}) 不一致")
                return None
            out[locale] = dict(zip(keys, values))
        return out

    out = {}
    for locale, pairs in payload.items():
        if not isinstance(pairs, dict):
            print(f"[FAIL] {name}: {locale} 既不是 keys 数组也不是对象")
            return None
        out[locale] = pairs
    return out


def main() -> int:
    check = "--check" in sys.argv
    files = sorted(BATCHES.glob("*.json"))
    if not files:
        print(f"[FAIL] {BATCHES} 下没有批次文件")
        return 1

    merged: dict[str, dict[str, str]] = {}
    for f in files:
        normalized = normalize(json.loads(f.read_text(encoding="utf-8")), f.name)
        if normalized is None:
            return 1
        for locale, pairs in normalized.items():
            merged.setdefault(locale, {}).update(pairs)

    failed = False
    for locale, pairs in merged.items():
        path = LOCALES / f"{locale}.json"
        if not path.exists():
            print(f"[FAIL] 语言包不存在: {locale}")
            failed = True
            continue
        data = json.loads(path.read_text(encoding="utf-8-sig"))

        missing = [k for k in pairs if not set_path(data, k, pairs[k])]
        if missing:
            print(f"[FAIL] {locale}: {len(missing)} 个路径不存在，前 5 个 {missing[:5]}")
            failed = True
            continue

        if not check:
            text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
            path.write_text(text, encoding="utf-8-sig")
        print(f"[ok] {locale}: 应用 {len(pairs)} 条（共 {len(files)} 个批次文件）")

    if check:
        print("\n--check 模式：未写文件")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
