"""The optional Excalidraw renderer and its bounded, data-only inputs."""
from pathlib import Path
import re
from typing import Literal

from pydantic import Field, model_validator

from .schema import Draft, StrictModel, check_schema


WHITEBOARD = "excalidraw"
STATE_SCHEMA = {"type": "object", "additionalProperties": False,
    "required": ["schema_version", "elements", "app_state"],
    "properties": {
        "schema_version": {"type": "integer", "enum": [1]},
        "elements": {"type": "array", "maxItems": 100,
                     "items": {"type": "object", "additionalProperties": True}},
        "app_state": {"type": "object", "additionalProperties": True},
        "seed": {"type": "array", "maxItems": 24,
                 "items": {"type": "object", "additionalProperties": True}},
    }}


class Element(StrictModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,48}$")
    type: Literal["rectangle", "ellipse", "diamond", "text", "line", "arrow"]
    x: float = Field(ge=-10000, le=10000)
    y: float = Field(ge=-10000, le=10000)
    width: float | None = Field(default=None, gt=0, le=4000)
    height: float | None = Field(default=None, gt=0, le=4000)
    text: str | None = Field(default=None, min_length=1, max_length=240)
    points: list[tuple[float, float]] | None = Field(default=None, min_length=2, max_length=20)
    start_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,48}$")
    end_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,48}$")
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")

    @model_validator(mode="after")
    def validate_element(self):
        if self.type == "text" and not (self.text or "").strip():
            raise ValueError("text requires a label")
        if (self.start_id or self.end_id) and self.type != "arrow":
            raise ValueError("only arrows bind to nodes")
        if self.type in {"line", "arrow"} and not (self.points or self.start_id and self.end_id):
            raise ValueError("line or arrow requires points or two bound nodes")
        return self


class OpenBoard(StrictModel):
    title: str = Field(min_length=1, max_length=120)
    elements: list[Element] = Field(min_length=1, max_length=24)


class BoardStep(StrictModel):
    result_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    revision: int = Field(ge=1)
    expected_state_seq: int = Field(ge=0)
    step_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,48}$")
    operation: Literal["apply_scene_patch", "focus_elements"]
    args: dict
    text: str = Field(min_length=1, max_length=120)


def scene_seed(elements):
    targets = {element.id: element.type for element in elements}
    if len(targets) != len(elements) or any(targets.get(target) not in {"rectangle", "ellipse", "diamond"}
            for element in elements for target in (element.start_id, element.end_id) if target):
        raise ValueError("duplicate scene IDs or missing arrow endpoints")
    value = {"schema_version": 1, "elements": [], "app_state": {},
             "seed": [element.model_dump(mode="json", exclude_none=True) for element in elements]}
    check_schema(STATE_SCHEMA, value)
    return value


def localize_font_fallback(bundle: Path):
    # 0.18.0 still registers a CDN fallback even when EXCALIDRAW_ASSET_PATH is set.
    # Keep that fallback inside the lease and fail if a future release changes it.
    code, count = re.subn(r'`https://esm\.sh/\$\{[^\n]{1,220}?/dist/prod/`',
                         'window.EXCALIDRAW_ASSET_PATH', bundle.read_text(encoding="utf-8"))
    if count != 1:
        raise ValueError("unexpected Excalidraw 0.18.0 font fallback")
    bundle.write_text(code, encoding="utf-8")


def renderer_draft():
    folder = Path(__file__).parent / "whiteboard_template"
    demo = [Element(id="input", type="rectangle", x=80, y=140, width=180, height=90, text="语音输入"),
            Element(id="output", type="rectangle", x=400, y=140, width=180, height=90, text="画板输出"),
            Element(id="flow", type="arrow", x=260, y=185, start_id="input", end_id="output")]
    return Draft.model_validate({"title": "Excalidraw", "manifest": {
        "template": "explore", "build_mode": "browser-bundle", "state_schema": STATE_SCHEMA,
        "initial_state": scene_seed(demo), "dependencies": [
            {"package": "@excalidraw/excalidraw", "version": "0.18.0", "assets": ["dist/prod/fonts"]},
            {"package": "react", "version": "19.0.0"}, {"package": "react-dom", "version": "19.0.0"},
        ]}, "files": {name: (folder / name).read_text(encoding="utf-8")
                      for name in ("index.html", "config.js", "editor.js")},
        "checks": [{"selector": ".excalidraw canvas"},
                   {"action": "apply_scene_patch", "args": {"add": [{"id": "cjk", "type": "text",
                     "x": 90, "y": 300, "text": "从历史恢复"}]}}]})
