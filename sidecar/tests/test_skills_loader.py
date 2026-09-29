import io
import zipfile

import pytest

from tlb_agent import skills_loader


def _skill(name: str) -> str:
    return f'''---
name: {name}
description: "Test skill {name}"
version: "1.0.0"
---
# {name}
'''


def _archive() -> bytes:
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr("marketingskills-main/skills/customer-research/SKILL.md", _skill("customer-research"))
        archive.writestr("marketingskills-main/skills/copywriting/SKILL.md", _skill("copywriting"))
    return content.getvalue()


class _Response:
    status_code = 200
    ok = True

    def __init__(self, content: bytes):
        self.content = content


def test_install_skills_from_github_can_select_specific_skills(tmp_path, monkeypatch):
    # conftest 的 autouse fixture 兜底设置了 TRILOBITE_DATA_DIR；清除后才能让
    # 本测试指定的 TLB_APP_DATA_DIR 决定 skills 落盘位置。
    monkeypatch.delenv("TRILOBITE_DATA_DIR", raising=False)
    monkeypatch.setenv("TLB_APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TLB_PROJECT_ID", "proj")
    monkeypatch.setattr(skills_loader.requests, "get", lambda *_args, **_kwargs: _Response(_archive()))

    installed = skills_loader.install_skills_from_github(
        str(tmp_path),
        "https://github.com/example/marketingskills",
        skill_ids=["customer-research"],
    )

    assert [skill["id"] for skill in installed] == ["customer-research"]
    assert (tmp_path / "projects" / "proj" / "skills" / "customer-research" / "SKILL.md").exists()
    assert not (tmp_path / "projects" / "proj" / "skills" / "copywriting").exists()


def test_install_skills_from_github_rejects_unknown_selected_skill(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TLB_PROJECT_ID", "proj")
    monkeypatch.setattr(skills_loader.requests, "get", lambda *_args, **_kwargs: _Response(_archive()))

    with pytest.raises(ValueError, match="Requested skills not found: unknown-skill"):
        skills_loader.install_skills_from_github(
            str(tmp_path),
            "https://github.com/example/marketingskills",
            skill_ids=["unknown-skill"],
        )
