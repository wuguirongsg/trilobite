"""技能加载器 — 读取内置与 vault 级 SKILL.md，返回 prompt 内容。"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import requests
import yaml


def _builtin_skills_dir() -> Path:
    return Path(os.path.dirname(__file__)).parent / "skills"


def _vault_skills_dir(vault_path: str) -> Path:
    from tlb_agent.core.paths import project_dir

    _ = vault_path
    return project_dir() / "skills"


def _enabled_config_path(vault_path: str) -> Path:
    return _vault_skills_dir(vault_path) / "enabled.json"


def _sanitize_skill_id(raw: str) -> str:
    """将任意字符串转为合法的 skill_id（小写字母+数字+连字符）。"""
    s = raw.lower().strip()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = s.strip("-")
    return s or "skill"


SKILL_TEMPLATE = """---
name: {name}
description: "Describe when this skill should be activated..."
version: "0.1.0"
---
# {name}

## Trigger
Describe what user inputs should trigger this skill.

## Instructions
Add the behavior guidance, methodology, or knowledge domain for the Agent here.

## Examples
Provide examples of expected behavior.
"""


def load_enabled_config(vault_path: str) -> dict[str, bool]:
    """读取 enabled.json，返回 {skill_id: enabled}。"""
    path = _enabled_config_path(vault_path)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_enabled_config(vault_path: str, config: dict[str, bool]) -> None:
    """写入 enabled.json。"""
    path = _enabled_config_path(vault_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")


def set_skill_enabled(vault_path: str, skill_id: str, enabled: bool) -> None:
    """设置单个技能的启用状态。"""
    config = load_enabled_config(vault_path)
    config[skill_id] = enabled
    save_enabled_config(vault_path, config)


def create_skill(vault_path: str, skill_id: str, name: str, description: str, content: str = "") -> dict:
    """在 vault 中创建新技能，返回元数据。{skill_id} 会自动 sanitize。
    如果提供了 content，直接写入；否则使用模板。
    """
    safe_id = _sanitize_skill_id(skill_id)
    skill_dir = _vault_skills_dir(vault_path) / safe_id
    if skill_dir.exists():
        raise FileExistsError(f"Skill '{safe_id}' already exists")
    skill_dir.mkdir(parents=True, exist_ok=True)
    if content and content.strip():
        # 用户提供了自定义内容 — 确保有 frontmatter
        if not content.strip().startswith("---"):
            front = f"---\nname: {name}\ndescription: \"{description}\"\nversion: \"0.1.0\"\n---\n\n"
            content = front + content
    else:
        content = SKILL_TEMPLATE.format(name=name, description=description)
    (skill_dir / "SKILL.md").write_text(content, encoding="utf-8")
    return {
        "id": safe_id,
        "name": name,
        "version": "0.1.0",
        "description": description,
        "source": "vault",
        "enabled": True,
    }


def edit_skill(vault_path: str, skill_id: str, content: str) -> dict:
    """编辑 vault 中已有技能的内容。只能编辑 source=vault 的技能（内置技能不可编辑）。
    content 为完整的 SKILL.md 内容（含 YAML frontmatter）。
    """
    skill_dir = _vault_skills_dir(vault_path) / skill_id
    if not skill_dir.exists():
        raise FileNotFoundError(f"Skill '{skill_id}' not found")
    if not skill_dir.is_relative_to(_vault_skills_dir(vault_path)):
        raise ValueError("Cannot edit skill outside vault skills dir")
    builtin_dir = _builtin_skills_dir() / skill_id
    if builtin_dir.exists() and not (_vault_skills_dir(vault_path) / skill_id).exists():
        raise PermissionError(f"Cannot edit builtin skill '{skill_id}'")
    (skill_dir / "SKILL.md").write_text(content, encoding="utf-8")
    # 重新解析 frontmatter 返回更新后的元数据
    parsed = _parse_skill_md(skill_dir / "SKILL.md")
    fm = parsed[0] if parsed else {}
    return {
        "id": skill_id,
        "name": fm.get("name", skill_id),
        "version": fm.get("version", "0.0.0"),
        "description": fm.get("description", ""),
        "source": "vault",
        "enabled": load_enabled_config(vault_path).get(skill_id, True),
    }


def delete_skill(vault_path: str, skill_id: str) -> None:
    """删除 vault 级技能目录。内置技能不可删除。"""
    skill_dir = _vault_skills_dir(vault_path) / skill_id
    if not skill_dir.exists():
        raise FileNotFoundError(f"Skill '{skill_id}' not found")
    if not skill_dir.is_relative_to(_vault_skills_dir(vault_path)):
        raise ValueError("Cannot delete skill outside vault skills dir")
    shutil.rmtree(skill_dir)

    config = load_enabled_config(vault_path)
    config.pop(skill_id, None)
    save_enabled_config(vault_path, config)


def install_skills_from_github(
    vault_path: str,
    github_url: str,
    skill_ids: list[str] | None = None,
) -> list[dict]:
    """从 GitHub 仓库下载并安装技能。扫描 repo 中所有 SKILL.md，复制到 vault skills 目录。

    skill_ids 非空时仅安装这些技能 ID（匹配目录名或 frontmatter name）。
    返回已安装的技能元数据列表。
    """
    parsed = urlparse(github_url)
    path_parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(path_parts) < 2:
        raise ValueError(f"Invalid GitHub URL: {github_url}. Expected: https://github.com/owner/repo")

    owner, repo = path_parts[0], path_parts[1]
    branch = "main"
    if len(path_parts) >= 4 and path_parts[2] == "tree":
        branch = "/".join(path_parts[3:])

    archive_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{branch}.zip"

    resp = requests.get(archive_url, timeout=60, allow_redirects=True)
    if resp.status_code == 404:
        # 尝试 master 分支
        archive_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/master.zip"
        resp = requests.get(archive_url, timeout=60, allow_redirects=True)
    if not resp.ok:
        raise RuntimeError(f"Failed to download {archive_url}: {resp.status_code}")

    import zipfile
    import io

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            zf.extractall(tmp)

        # 找到解压后的根目录（通常是 repo-branch/）
        extracted_dirs = [d for d in tmp.iterdir() if d.is_dir()]
        if not extracted_dirs:
            raise RuntimeError("Archive contains no directories")
        root = extracted_dirs[0]

        # 扫描所有 SKILL.md 文件
        installed: list[dict] = []
        requested_ids = {_sanitize_skill_id(skill_id) for skill_id in (skill_ids or [])}
        found_requested_ids: set[str] = set()
        candidates: list[tuple[str, Path, dict]] = []
        for skill_md in sorted(root.rglob("SKILL.md")):
            parsed = _parse_skill_md(skill_md)
            if parsed is None:
                continue
            fm, _body = parsed
            # 使用 skill_md 的父目录名作为 skill_id
            skill_id = _sanitize_skill_id(fm.get("name", skill_md.parent.name))
            directory_id = _sanitize_skill_id(skill_md.parent.name)
            if requested_ids and skill_id not in requested_ids and directory_id not in requested_ids:
                continue
            found_requested_ids.update({skill_id, directory_id} & requested_ids)
            candidates.append((skill_id, skill_md, fm))

        if requested_ids:
            missing_ids = requested_ids - found_requested_ids
            if missing_ids:
                raise ValueError(f"Requested skills not found: {', '.join(sorted(missing_ids))}")

        if not candidates:
            raise RuntimeError("No valid SKILL.md files found in the repository")

        vault_skills = _vault_skills_dir(vault_path)
        vault_skills.mkdir(parents=True, exist_ok=True)

        for skill_id, skill_md, fm in candidates:
            target_dir = vault_skills / skill_id
            if target_dir.exists():
                shutil.rmtree(target_dir)

            # 复制 skill 目录（含 references/ 等子目录）
            shutil.copytree(skill_md.parent, target_dir, dirs_exist_ok=True)

            installed.append({
                "id": skill_id,
                "name": fm.get("name", skill_id),
                "version": fm.get("version", "0.0.0"),
                "description": fm.get("description", ""),
                "source": "vault",
                "enabled": True,
            })

        # 自动启用新安装的技能
        config = load_enabled_config(vault_path)
        for s in installed:
            config[s["id"]] = True
        save_enabled_config(vault_path, config)

        return installed


def _parse_skill_md(file_path: Path) -> tuple[dict, str] | None:
    """解析 SKILL.md 文件，返回 (frontmatter_dict, markdown_body)。"""
    if not file_path.exists():
        return None
    content = file_path.read_text(encoding="utf-8")
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
    if not match:
        return None
    try:
        frontmatter = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return None
    body = content[match.end():].strip()
    return frontmatter, body


def _collect_skills(skills_dir: Path, source: str) -> list[dict]:
    """扫描目录下所有 SKILL.md，返回技能元数据列表。"""
    results: list[dict] = []
    if not skills_dir.exists():
        return results
    for skill_dir in sorted(skills_dir.iterdir()):
        if not skill_dir.is_dir():
            continue
        skill_md = skill_dir / "SKILL.md"
        parsed = _parse_skill_md(skill_md)
        if parsed is None:
            continue
        fm, _body = parsed
        skill_id = skill_dir.name
        results.append({
            "id": skill_id,
            "name": fm.get("name", skill_id),
            "version": fm.get("version", "0.0.0"),
            "description": fm.get("description", ""),
            "source": source,
        })
    return results


def list_all_skills(vault_path: str) -> list[dict]:
    """返回所有可用技能（内置 + vault 级），vault 级同名覆盖内置。"""
    enabled = load_enabled_config(vault_path)
    builtin = _collect_skills(_builtin_skills_dir(), source="builtin")
    vault = _collect_skills(_vault_skills_dir(vault_path), source="vault")

    seen: dict[str, dict] = {}
    for s in builtin:
        seen[s["id"]] = s
    for s in vault:
        seen[s["id"]] = s

    result: list[dict] = []
    for s in sorted(seen.values(), key=lambda s: s["id"]):
        s["enabled"] = enabled.get(s["id"], True)  # 内置技能默认启用
        result.append(s)
    return result


def load_builtin_skill_prompt(skill_id: str) -> str | None:
    """Read a bundled guide without consulting the selected project's overrides."""
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", skill_id):
        return None
    parsed = _parse_skill_md(_builtin_skills_dir() / skill_id / "SKILL.md")
    return parsed[1] if parsed else None


def load_skill_prompt(skill_id: str, vault_path: str) -> str | None:
    """读取指定技能的 SKILL.md body 内容。vault 级优先。"""
    vault_dir = _vault_skills_dir(vault_path)
    vault_file = vault_dir / skill_id / "SKILL.md"
    if vault_file.exists():
        parsed = _parse_skill_md(vault_file)
        if parsed:
            return parsed[1]

    return load_builtin_skill_prompt(skill_id)


def load_skill_quickstart(skill_id: str, vault_path: str) -> str | None:
    """读取技能的常驻速查（同目录 `QUICKSTART.md`，可选）。vault 级优先。

    技能正文改为渐进披露：常驻只放速查，完整规范按意图 / 显式 load_skill 注入。
    速查缺失时返回 None，调用方必须回退完整正文——不能退化成「工具在手、用法缺席」。
    """
    vault_file = _vault_skills_dir(vault_path) / skill_id / "QUICKSTART.md"
    builtin_file = _builtin_skills_dir() / skill_id / "QUICKSTART.md"
    for path in (vault_file, builtin_file):
        if not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            return text
    return None


def _tokenize_for_match(text: str) -> set[str]:
    """将文本拆分为用于匹配的 token 集合。中文按双字切分，英文按单词。"""
    tokens: set[str] = set()
    # 英文单词
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if len(w) > 2:
            tokens.add(w)
    # 中文双字
    chinese = re.findall(r"[\u4e00-\u9fff]+", text)
    for seg in chinese:
        for i in range(len(seg) - 1):
            tokens.add(seg[i:i + 2])
    return tokens


def score_skill_relevance(description: str, user_message: str) -> float:
    """根据技能描述与用户消息的关键词重叠度计算相关性分数 (0-1)。"""
    desc_tokens = _tokenize_for_match(description)
    msg_tokens = _tokenize_for_match(user_message)
    if not desc_tokens or not msg_tokens:
        return 0.0
    overlap = desc_tokens & msg_tokens
    return len(overlap) / len(desc_tokens)


def build_skill_catalog(skills: list[dict], auto_loaded_ids: set[str]) -> str:
    """构建紧凑的「技能目录」Markdown，用于注入 system prompt。

    auto_loaded_ids 中的技能标注为「已加载」，其余仅列名称 + 一行描述。
    """
    auto: list[str] = []
    available: list[str] = []
    for s in skills:
        desc = s.get("description", "").replace("\n", " ").strip()
        short_desc = desc[:120] + ("..." if len(desc) > 120 else "")
        if s["id"] in auto_loaded_ids:
            auto.append(f"- **{s['name']}** (`{s['id']}`)：{short_desc} ✅ 已加载")
        else:
            available.append(f"- **{s['name']}** (`{s['id']}`)：{short_desc}")

    parts: list[str] = []
    if auto:
        parts.append("### 已加载技能\n" + "\n".join(auto))
    if available:
        parts.append(
            "### 可用技能（按需加载）\n"
            + "\n".join(available)
            + "\n\n> 如需使用以上技能，调用 `load_skill(skill_id)` 加载其完整指引。"
        )
    return "\n\n".join(parts)


def smart_load_skills(
    enabled_ids: list[str],
    user_message: str,
    vault_path: str,
    max_auto: int = 3,
) -> tuple[list[str], str, set[str]]:
    """智能加载技能：自动加载最相关的 top-N 技能全文 + 构建剩余技能目录。

    Returns:
        (auto_loaded_prompts, catalog_markdown, auto_loaded_ids)
    """
    all_skills = list_all_skills(vault_path)
    enabled_map = {s["id"]: s for s in all_skills if s["id"] in enabled_ids}

    if not enabled_map or not user_message.strip():
        return [], "", set()

    # 对已启用的技能按相关性评分
    scored: list[tuple[str, float]] = []
    for skill_id, s in enabled_map.items():
        score = score_skill_relevance(s.get("description", ""), user_message)
        scored.append((skill_id, score))
    scored.sort(key=lambda x: -x[1])

    # 自动加载 top-N（分数 > 0 的，最多 max_auto 个）
    auto_loaded_ids: set[str] = set()
    auto_prompts: list[str] = []
    for skill_id, score in scored[:max_auto]:
        if score > 0:
            prompt = load_skill_prompt(skill_id, vault_path)
            if prompt:
                auto_prompts.append(prompt)
                auto_loaded_ids.add(skill_id)

    # 构建目录（剩余未自动加载的技能）
    catalog = build_skill_catalog(
        [s for s in all_skills if s["id"] in enabled_ids],
        auto_loaded_ids,
    )

    return auto_prompts, catalog, auto_loaded_ids


def load_enabled_skill_prompts(enabled_skills: list[str], vault_path: str) -> list[str]:
    """返回已启用技能的 prompt 内容列表（全量加载，用于需要全量的场景）。"""
    prompts: list[str] = []
    for skill_id in enabled_skills:
        content = load_skill_prompt(skill_id, vault_path)
        if content:
            prompts.append(content)
    return prompts
