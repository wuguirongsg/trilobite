from __future__ import annotations

import json
import math
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_JSON = 131072


def relative_path(value: str) -> str:
    path = PurePosixPath(value)
    if (not value or len(value) > 240 or "\\" in value or ":" in value or "\x00" in value
            or path.is_absolute() or any(p in {"", ".", ".."} for p in value.split("/"))
            or value.startswith("__presentation/")):
        raise ValueError("invalid package-relative path")
    return value


def json_value(value, *, limit: int = MAX_JSON):
    def walk(node, depth=0):
        if depth > 20:
            raise ValueError("JSON nesting limit")
        if isinstance(node, float) and not math.isfinite(node):
            raise ValueError("finite numbers required")
        if isinstance(node, dict):
            if not all(isinstance(k, str) for k in node):
                raise ValueError("string keys required")
            for item in node.values():
                walk(item, depth + 1)
        elif isinstance(node, list):
            for item in node:
                walk(item, depth + 1)
        elif node is not None and not isinstance(node, (str, bool, int, float)):
            raise ValueError("plain JSON required")
    walk(value)
    if len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()) > limit:
        raise ValueError("JSON size limit")
    return value


def check_schema(schema: dict, value):
    """Bounded JSON Schema subset; remote refs and executable validators are absent."""
    json_value(schema, limit=32768)
    allowed = {"type", "properties", "required", "additionalProperties", "items", "enum",
               "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems", "description"}

    def check(spec, node, depth=0):
        if not isinstance(spec, dict) or set(spec) - allowed or depth > 16:
            raise ValueError("unsupported state/action schema")
        declared = spec.get("type")
        if declared is not None and (
                not isinstance(declared, (str, list)) or (isinstance(declared, list) and not declared)):
            raise ValueError("unsupported state/action schema")
        types = {"object": lambda x: isinstance(x, dict), "array": lambda x: isinstance(x, list),
                 "string": lambda x: isinstance(x, str), "number": lambda x: type(x) in (int, float),
                 "integer": lambda x: type(x) is int, "boolean": lambda x: type(x) is bool,
                 "null": lambda x: x is None}
        # type 允许联合（[..., "null"]）；type 缺失时按 JSON Schema 语义匹配任意值。
        kinds = [] if declared is None else declared if isinstance(declared, list) else [declared]
        if any(not isinstance(item, str) or item not in types for item in kinds):
            raise ValueError("unsupported state/action schema")
        if kinds:
            kind = next((item for item in kinds if types[item](node)), None)
            if kind is None:
                raise ValueError("schema type mismatch")
        elif {"properties", "required", "additionalProperties"} & set(spec):
            kind = "object" if isinstance(node, dict) else None
        else:
            kind = None
        if "enum" in spec and node not in spec["enum"]:
            raise ValueError("schema enum mismatch")
        if kind == "object":
            props = spec.get("properties", {})
            if not isinstance(props, dict) or set(spec.get("required", [])) - node.keys():
                raise ValueError("schema required fields")
            if ("properties" in spec and spec.get("additionalProperties", False) is not True
                    and node.keys() - props.keys()):
                raise ValueError("schema additional fields")
            for key, item in node.items():
                if key in props:
                    check(props[key], item, depth + 1)
        elif kind == "array":
            if not spec.get("minItems", 0) <= len(node) <= spec.get("maxItems", 1024):
                raise ValueError("schema array limit")
            # 未声明 items 表示元素任意，不能拿 {} 去校验元素（那会误判 schema type mismatch）。
            if "items" in spec:
                for item in node:
                    check(spec["items"], item, depth + 1)
        elif kind == "string":
            if not spec.get("minLength", 0) <= len(node) <= spec.get("maxLength", 32768):
                raise ValueError("schema string limit")
        elif kind in {"number", "integer"}:
            if not math.isfinite(node) or not spec.get("minimum", -math.inf) <= node <= spec.get("maximum", math.inf):
                raise ValueError("schema number range")
    json_value(value)
    check(schema, value)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Dependency(StrictModel):
    package: str = Field(pattern=r"^(?:@[a-z0-9._-]+/)?[a-z0-9][a-z0-9._-]*$", max_length=160)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?$", max_length=80)
    assets: list[str] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def paths(self):
        for path in self.assets:
            relative_path(path)
        return self


class Manifest(StrictModel):
    schema_version: Literal[1] = 1
    runtime_api: Literal["1"] = "1"
    template: Literal["document", "explain", "explore"] = "explain"
    entry: str = "index.html"
    build_mode: Literal["static-assets", "browser-bundle"] = "static-assets"
    wasm: bool = False
    dependencies: list[Dependency] = Field(default_factory=list, max_length=12)
    state_schema_version: int = Field(default=1, ge=1, le=1000)
    state_schema: dict = Field(default_factory=lambda: {"type": "object", "additionalProperties": True})
    initial_state: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_content(self):
        relative_path(self.entry)
        if "/" in self.entry or not self.entry.endswith(".html"):
            raise ValueError("entry must be a top-level HTML file")
        if len({x.package for x in self.dependencies}) != len(self.dependencies):
            raise ValueError("duplicate dependencies")
        check_schema(self.state_schema, self.initial_state)
        return self


class Draft(StrictModel):
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(default="", max_length=500)
    manifest: Manifest
    files: dict[str, str] = Field(min_length=1, max_length=60)
    checks: list[dict] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def source_files(self):
        json_value(self.checks, limit=32768)
        for path, content in self.files.items():
            relative_path(path)
            if path.startswith("deps/") or path in {"manifest.json", "lock.json"}:
                raise ValueError("reserved file path")
            if len(content.encode()) > 262144:
                raise ValueError("source file too large")
        if self.manifest.entry not in self.files or sum(len(x.encode()) for x in self.files.values()) > 524288:
            raise ValueError("missing entry or source size limit")
        return self
