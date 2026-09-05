"""用户数据库工具：只读 SQL + 结构化批量行写（经 Rust Host API）。

权限：
- 任意表：list / schema / SELECT
- 建库/建表：免授权，新建表 owner=agent
- agent 表：批量 insert/update/delete 免授权
- user 表：批量行写需本对话授权（由 research_agent 门控 + Host grant）
"""
from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from inknote_agent.core import host_client
from inknote_agent.core.db_grants import has_grant


def _j(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def list_databases() -> str:
    """列出 vault 内所有用户数据库及表概览（含每表 owner=user|agent）。"""
    try:
        return _j(host_client.list_databases())
    except Exception as e:
        return f"列出数据库失败: {e}"


def get_database_schema(db_id: str) -> str:
    """获取指定数据库的全部表结构（列类型、行数、owner）。

    db_id: 数据库 UUID（来自 list_databases）
    """
    try:
        return _j(host_client.get_database_schema(db_id))
    except Exception as e:
        return f"获取 schema 失败: {e}"


def query_database(db_id: str, sql: str) -> str:
    """对用户数据库执行只读 SQL（仅 SELECT/WITH），用于数据分析。

    db_id: 数据库 UUID
    sql: 只读查询；禁止 INSERT/UPDATE/DELETE/DDL
    """
    try:
        return _j(host_client.query_database(db_id, sql))
    except Exception as e:
        return f"查询失败: {e}"


def create_database(name: str) -> str:
    """新建一个空数据库（免授权）。返回含 id 的元数据，后续建表请用该 id。"""
    try:
        return _j(host_client.create_database(name))
    except Exception as e:
        return f"创建数据库失败: {e}"


def create_table(
    db_id: str,
    table_name: str,
    columns: list[dict[str, Any]],
    description: str = "",
) -> str:
    """在指定库中新建表（免授权，owner=agent，可自由写入）。

    columns: [{ "name": "列名", "type": "文本|数字|整数|日期|布尔|单选", "options": [], "comment": "" }]
    """
    try:
        # normalize type key for Rust ColumnDef (col_type via serde rename "type")
        norm = []
        for c in columns:
            item = {
                "name": c.get("name") or c.get("column_name"),
                "type": c.get("type") or c.get("col_type") or "文本",
                "options": c.get("options") or [],
                "comment": c.get("comment") or "",
            }
            if not item["name"]:
                return "每列必须有 name"
            norm.append(item)
        return _j(host_client.create_table(db_id, table_name, norm, description))
    except Exception as e:
        return f"创建表失败: {e}"


class _InsertArgs(BaseModel):
    db_id: str = Field(description="数据库 UUID")
    table_name: str = Field(description="表名")
    rows: list[dict[str, Any]] = Field(description="要插入的行对象数组（批量）")
    session_id: str = Field(default="", description="当前对话 ID（系统注入，可省略）")


class _UpdateArgs(BaseModel):
    db_id: str
    table_name: str
    updates: list[dict[str, Any]] = Field(
        description="批量更新：每项必须含 _rowid，其余为要改的字段"
    )
    session_id: str = Field(default="")


class _DeleteArgs(BaseModel):
    db_id: str
    table_name: str
    row_ids: list[str] = Field(description="要删除的 _rowid 列表（批量）")
    session_id: str = Field(default="")


def _insert_rows_impl(db_id: str, table_name: str, rows: list[dict[str, Any]], session_id: str = "") -> str:
    if not rows:
        return "rows 不能为空"
    try:
        return _j(host_client.insert_rows(db_id, table_name, rows, session_id or "unknown"))
    except Exception as e:
        return f"插入失败: {e}"


def _update_rows_impl(
    db_id: str, table_name: str, updates: list[dict[str, Any]], session_id: str = ""
) -> str:
    if not updates:
        return "updates 不能为空"
    try:
        return _j(host_client.update_rows(db_id, table_name, updates, session_id or "unknown"))
    except Exception as e:
        return f"更新失败: {e}"


def _delete_rows_impl(db_id: str, table_name: str, row_ids: list[str], session_id: str = "") -> str:
    if not row_ids:
        return "row_ids 不能为空"
    try:
        return _j(host_client.delete_rows(db_id, table_name, row_ids, session_id or "unknown"))
    except Exception as e:
        return f"删除失败: {e}"


# LangChain tools（只读 + 建库建表 always-on）
list_databases_tool = StructuredTool.from_function(
    func=list_databases,
    name="list_databases",
    description=list_databases.__doc__ or "列出数据库",
)
get_database_schema_tool = StructuredTool.from_function(
    func=get_database_schema,
    name="get_database_schema",
    description=get_database_schema.__doc__ or "获取 schema",
)
query_database_tool = StructuredTool.from_function(
    func=query_database,
    name="query_database",
    description=query_database.__doc__ or "只读 SQL 查询",
)
create_database_tool = StructuredTool.from_function(
    func=create_database,
    name="create_database",
    description=create_database.__doc__ or "新建数据库",
)
create_table_tool = StructuredTool.from_function(
    func=create_table,
    name="create_table",
    description=create_table.__doc__ or "新建表",
)

insert_rows_tool = StructuredTool.from_function(
    func=_insert_rows_impl,
    name="insert_rows",
    description=(
        "批量插入行。agent 自建表可直接写；用户表需本对话授权。"
        "rows 为对象数组。成功返回插入的 _rowid 列表。"
    ),
    args_schema=_InsertArgs,
)
update_rows_tool = StructuredTool.from_function(
    func=_update_rows_impl,
    name="update_rows",
    description=(
        "批量更新行。每项必须含 _rowid 及要修改的字段。"
        "agent 自建表可直接写；用户表需本对话授权。"
    ),
    args_schema=_UpdateArgs,
)
delete_rows_tool = StructuredTool.from_function(
    func=_delete_rows_impl,
    name="delete_rows",
    description=(
        "批量删除行（按 _rowid 列表）。"
        "agent 自建表可直接写；用户表需本对话授权。"
    ),
    args_schema=_DeleteArgs,
)

DATABASE_READ_TOOLS = [
    list_databases_tool,
    get_database_schema_tool,
    query_database_tool,
    create_database_tool,
    create_table_tool,
]

DATABASE_WRITE_TOOLS = [
    insert_rows_tool,
    update_rows_tool,
    delete_rows_tool,
]

DATABASE_TOOLS = DATABASE_READ_TOOLS + DATABASE_WRITE_TOOLS

# 用户表行写：需授权（动态：已有 grant 则跳过弹窗）
USER_TABLE_WRITE_TOOLS: frozenset[str] = frozenset(
    {"insert_rows", "update_rows", "delete_rows"}
)


def needs_user_table_auth(tool_name: str, args: dict[str, Any], session_id: str) -> bool:
    """是否需要对本调用弹授权窗。已有本对话 grant 则 False。"""
    if tool_name not in USER_TABLE_WRITE_TOOLS:
        return False
    db_id = str(args.get("db_id") or "")
    table = str(args.get("table_name") or "")
    if not db_id or not table or not session_id:
        return True
    if has_grant(session_id, db_id, table):
        return False
    # 查 owner：agent 表不需要授权
    try:
        schema = host_client.get_database_schema(db_id)
        for tmeta in schema:
            if tmeta.get("name") == table:
                owner = (tmeta.get("owner") or "user").lower()
                return owner != "agent"
    except Exception:
        return True
    return True
