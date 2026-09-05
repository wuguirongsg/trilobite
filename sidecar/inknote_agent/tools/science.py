"""科学数据分析工具（需在 Settings 中启用）。

工具列表：
  analyze_dataset   — 加载 CSV/JSON/Excel 数据集，返回描述性统计
  plot_chart        — 生成 matplotlib 图表，保存为 PNG
  correlation_matrix — 数值列相关性矩阵

依赖 pandas / numpy / matplotlib，默认不安装。
首次启用时 Settings 会触发安装，或手动: pip install pandas numpy matplotlib
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from langchain_core.tools import tool

from inknote_agent.core import host_client
from inknote_agent.core.settings import AgentSettings


def _vault_path() -> Path:
    s = AgentSettings()
    if not s.inknote_vault_path:
        raise ValueError("vault path 未配置")
    return Path(s.inknote_vault_path).resolve()


def _resolve_path(filepath: str) -> Path:
    """解析相对或绝对路径到 vault 内文件。"""
    vault = _vault_path()
    p = Path(filepath)
    if p.is_absolute():
        target = p.resolve()
    else:
        target = (vault / p).resolve()
    if not str(target).startswith(str(vault)):
        raise ValueError(f"路径不在 vault 范围内: {filepath}")
    return target


def _check_packages() -> str | None:
    """检查科学包是否安装，未安装返回人类可读错误信息。"""
    missing = []
    for pkg in ("pandas", "numpy", "matplotlib"):
        try:
            __import__(pkg)
        except ImportError:
            missing.append(pkg)
    if missing:
        return (
            f"科学数据分析工具未安装，缺少: {', '.join(missing)}。\n"
            f"请在 InkNote Settings 中启用「科学数据分析工具」自动安装，"
            f"或手动在 sidecar 目录执行: pip install pandas numpy matplotlib"
        )
    return None


def setup_matplotlib_cn_font() -> None:
    """跨平台自动探测系统中所有 CJK 中文字体，显式注册并注入 Matplotlib font.sans-serif 列表中。"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        from matplotlib import font_manager as _fm
    except ImportError:
        return

    _CN_FAMILY_NAMES = [
        "PingFang SC", "PingFang TC", "PingFang HK",
        "STHeiti", "Heiti SC", "Heiti TC",
        "Microsoft YaHei", "微软雅黑",
        "SimHei", "黑体", "SimSun", "宋体", "KaiTi", "楷体",
        "WenQuanYi Micro Hei", "WenQuanYi Zen Hei",
        "Noto Sans CJK SC", "Noto Sans CJK TC",
        "Source Han Sans CN", "Source Han Sans SC",
        "Droid Sans Fallback",
        "Arial Unicode MS",
    ]

    for f in list(_fm.fontManager.ttflist):
        if f.name in _CN_FAMILY_NAMES:
            try:
                _fm.fontManager.addfont(f.fname)
            except Exception:
                pass

    found_families = list(set(f.name for f in _fm.fontManager.ttflist if f.name in _CN_FAMILY_NAMES))

    if found_families:
        matplotlib.rcParams["font.family"] = "sans-serif"
        curr_sans = list(matplotlib.rcParams.get("font.sans-serif", []))
        new_sans = found_families + [f for f in curr_sans if f not in found_families]
        matplotlib.rcParams["font.sans-serif"] = new_sans

    matplotlib.rcParams["axes.unicode_minus"] = False


# 模块导入时自动执行一次全局字体设置
setup_matplotlib_cn_font()




# ── analyze_dataset ───────────────────────────────────────────────────────────


@tool
def analyze_dataset(filepath: str, max_rows: int = 10000) -> str:
    """加载 CSV/JSON/Excel 数据集，返回描述性统计与数据概览。

    filepath: 数据文件路径（相对于 vault 或绝对路径）
              支持 .csv / .json / .xlsx / .xls 格式
    max_rows: 最大读取行数（默认 10000，超出则截断）

    返回：行数、列数、列名与类型、缺失值、数值列统计（均值/标准差/分位数）。
    适用于对 save_data_file 下载的数据集做初步探索。
    """
    err = _check_packages()
    if err:
        return err

    import numpy as np
    import pandas as pd

    try:
        target = _resolve_path(filepath)
        if not target.exists():
            return f"文件不存在: {filepath}"
        ext = target.suffix.lower()
    except ValueError as e:
        return str(e)

    try:
        if ext == ".csv":
            df = pd.read_csv(target, nrows=max_rows)
        elif ext == ".json":
            df = pd.read_json(target)
            if max_rows and len(df) > max_rows:
                df = df.head(max_rows)
        elif ext in (".xlsx", ".xls"):
            df = pd.read_excel(target, nrows=max_rows)
        else:
            return f"不支持的文件格式 '{ext}'，仅支持 .csv / .json / .xlsx / .xls"
    except Exception as e:
        return f"读取文件失败: {e}"

    if df.empty:
        return "数据集为空。"

    lines = [f"**数据集概览**: {target.name}", f"- 行数: {len(df):,} | 列数: {len(df.columns)}"]
    truncated = len(df) >= max_rows and ext != ".json"
    if truncated:
        lines.append(f"- ⚠️ 数据已截断至前 {max_rows:,} 行（原始文件可能更大）")

    lines.append("\n**列信息**:")
    dtypes = df.dtypes
    missing = df.isnull().sum()
    for col in df.columns:
        dtype_str = str(dtypes[col])
        miss_str = f" (缺失 {missing[col]})" if missing[col] > 0 else ""
        lines.append(f"- `{col}`: {dtype_str}{miss_str}")

    # 数值列统计
    num_cols = df.select_dtypes(include=[np.number]).columns.tolist()
    if num_cols:
        lines.append("\n**数值列统计**:")
        try:
            stats = df[num_cols].describe().to_string()
            lines.append(f"```\n{stats}\n```")
        except Exception:
            lines.append("（无法计算统计信息）")

    # 分类列预览
    cat_cols = df.select_dtypes(include=["object", "category"]).columns.tolist()
    if cat_cols:
        lines.append("\n**分类列唯一值数量**:")
        for col in cat_cols[:10]:
            try:
                n_unique = df[col].nunique()
                top_val = df[col].value_counts().index[0] if n_unique > 0 else "—"
                lines.append(f"- `{col}`: {n_unique} 个唯一值，最常见: {str(top_val)[:50]}")
            except Exception:
                pass

    return "\n".join(lines)


# ── plot_chart ─────────────────────────────────────────────────────────────────

_CHART_TYPES = {"line", "bar", "scatter", "histogram", "box"}


@tool
def plot_chart(
    filepath: str,
    x_column: str = "",
    y_column: str = "",
    chart_type: str = "bar",
    title: str = "",
    folder: str = "",
) -> str:
    """从数据集生成 matplotlib 图表，保存为 PNG 到 vault `.inknote/assets/`。

    filepath:   数据文件路径（.csv / .json / .xlsx）
    x_column:   X 轴列名（histogram 时忽略）
    y_column:   Y 轴列名（histogram 时忽略）
    chart_type: 图表类型 — line / bar / scatter / histogram / box（默认 bar）
    title:      图表标题（可选）
    folder:     与 create_note 的 folder 保持一致，用于生成正确的 Markdown 相对路径

    返回：markdown_path 与可直接粘贴的 Markdown 图片片段。
    """
    err = _check_packages()
    if err:
        return err

    import pandas as pd
    import matplotlib.pyplot as plt
    try:
        target = _resolve_path(filepath)
        if not target.exists():
            return f"文件不存在: {filepath}"
    except ValueError as e:
        return str(e)

    ext = target.suffix.lower()
    try:
        if ext == ".csv":
            df = pd.read_csv(target)
        elif ext == ".json":
            df = pd.read_json(target)
        elif ext in (".xlsx", ".xls"):
            df = pd.read_excel(target)
        else:
            return f"不支持的文件格式 '{ext}'"
    except Exception as e:
        return f"读取文件失败: {e}"

    if df.empty:
        return "数据集为空，无法绘图。"

    ct = chart_type if chart_type in _CHART_TYPES else "bar"

    try:
        fig, ax = plt.subplots(figsize=(10, 6))

        if ct == "histogram":
            cols = df.select_dtypes(include=[np.number]).columns.tolist()
            if not cols:
                return "没有数值列可用于直方图。"
            col = x_column if x_column in df.columns else cols[0]
            ax.hist(df[col].dropna(), bins=20, edgecolor="white", alpha=0.7)
            ax.set_xlabel(col)
            ax.set_ylabel("频次")
        elif ct == "box":
            cols = df.select_dtypes(include=[np.number]).columns.tolist()
            if not cols:
                return "没有数值列可用于箱线图。"
            plot_cols = [c for c in cols[:8] if df[c].notna().sum() > 0]
            if not plot_cols:
                return "所有数值列均为空。"
            ax.boxplot([df[c].dropna().values for c in plot_cols], labels=plot_cols)
        elif ct == "scatter":
            num_cols = df.select_dtypes(include=[np.number]).columns.tolist()
            if len(num_cols) < 2:
                return f"散点图需要至少两列数值数据，当前只有 {len(num_cols)} 列。"
            xc = x_column if x_column in num_cols else num_cols[0]
            yc = y_column if y_column in num_cols else num_cols[1]
            ax.scatter(df[xc], df[yc], alpha=0.5, s=10)
            ax.set_xlabel(xc)
            ax.set_ylabel(yc)
        else:
            # line / bar: X 是分类列或第一列，Y 是数值列
            if x_column and x_column in df.columns:
                x_data = df[x_column]
                x_label = x_column
            else:
                x_data = df.iloc[:, 0]
                x_label = df.columns[0]

            num_cols = df.select_dtypes(include=[np.number]).columns.tolist()
            if y_column and y_column in num_cols:
                y_col = y_column
            elif num_cols:
                y_col = num_cols[0]
            else:
                return "没有数值列可作为 Y 轴。"

            agg = df.groupby(x_data)[y_col].mean().sort_values(ascending=False).head(30)
            if ct == "bar":
                ax.bar(range(len(agg)), agg.values, color="steelblue", edgecolor="white")
                ax.set_xticks(range(len(agg)))
                ax.set_xticklabels(agg.index, rotation=45, ha="right", fontsize=8)
            else:
                ax.plot(range(len(agg)), agg.values, marker="o", linewidth=2)
                ax.set_xticks(range(len(agg)))
                ax.set_xticklabels(agg.index, rotation=45, ha="right", fontsize=8)
            ax.set_ylabel(y_col)

        chart_title = title or f"{target.stem} — {ct}"
        ax.set_title(chart_title, fontsize=14)
        fig.tight_layout()

        import io

        safe_name = re.sub(r"[^\w\u4e00-\u9fff\-]", "_", target.stem)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
        plt.close(fig)
        png_bytes = buf.getvalue()

        saved = host_client.save_asset(
            png_bytes,
            "image/png",
            original_name=f"{safe_name}_{ct}.png",
            folder=folder,
        )
        markdown_path = saved["markdown_path"]
        snippet = f"![{chart_title}]({markdown_path})"
        return (
            f"图表已生成并保存\n"
            f"- markdown_path: {markdown_path}\n"
            f"- 类型: {ct} | 数据: {target.name} | 尺寸: {len(png_bytes) / 1024:.0f} KB\n"
            f"- 插入笔记请使用: {snippet}"
        )
    except Exception as e:
        try:
            plt.close("all")
        except Exception:
            pass
        return f"绘图失败: {e}"


# ── correlation_matrix ────────────────────────────────────────────────────────

@tool
def correlation_matrix(filepath: str) -> str:
    """计算数据集数值列之间的相关性矩阵。

    filepath: 数据文件路径（.csv / .json / .xlsx）

    返回：相关性矩阵表格，值越接近 ±1 相关性越强。
    """
    err = _check_packages()
    if err:
        return err
    import pandas as pd

    try:
        target = _resolve_path(filepath)
        if not target.exists():
            return f"文件不存在: {filepath}"
    except ValueError as e:
        return str(e)

    ext = target.suffix.lower()
    try:
        if ext == ".csv":
            df = pd.read_csv(target, nrows=5000)
        elif ext == ".json":
            df = pd.read_json(target)
        elif ext in (".xlsx", ".xls"):
            df = pd.read_excel(target, nrows=5000)
        else:
            return f"不支持的文件格式 '{ext}'"
    except Exception as e:
        return f"读取文件失败: {e}"

    num_df = df.select_dtypes(include=["number"])
    if num_df.shape[1] < 2:
        return "数据集中少于 2 个数值列，无法计算相关性。"

    try:
        corr = num_df.corr()
        return f"**相关性矩阵** ({target.name})\n```\n{corr.to_string()}\n```"
    except Exception as e:
        return f"计算相关性失败: {e}"


@tool
def save_local_image_to_vault(filepath: str, keep_original: bool = False) -> str:
    """将本地磁盘上的图片文件（例如在工作目录下生成的临时图表）保存并导入到 Vault 的资产目录中。

    filepath:      本地图片文件路径（如 'category_sales_profit.png' 或绝对路径）
    keep_original: 是否保留原本地文件，默认为 False（即导入后自动删除原文件，保持工作目录整洁）

    返回：markdown_path 与可直接粘贴的 Markdown 图片片段。
    """
    import mimetypes
    from pathlib import Path

    try:
        p = Path(filepath).resolve()
        if not p.exists():
            return f"文件不存在: {filepath}"
        if not p.is_file():
            return f"路径不是文件: {filepath}"

        # 检查文件大小限制 10MB
        size = p.stat().st_size
        if size > 10 * 1024 * 1024:
            return "文件不能超过 10 MB"

        mime_type, _ = mimetypes.guess_type(p)
        if not mime_type or not mime_type.startswith("image/"):
            mime_type = "image/png"

        image_bytes = p.read_bytes()
        saved = host_client.save_asset(
            image_bytes,
            mime_type,
            original_name=p.name,
        )

        if not keep_original:
            try:
                p.unlink()
            except Exception as e:
                return f"图片已导入 Vault，但删除本地临时文件失败: {e}\nmarkdown_path: {saved['markdown_path']}"

        markdown_path = saved["markdown_path"]
        snippet = f"![{p.stem}]({markdown_path})"
        return (
            f"本地图片已成功导入到 Vault 资产目录：\n"
            f"- markdown_path: {markdown_path}\n"
            f"- 插入笔记请使用: {snippet}"
        )
    except Exception as e:
        return f"导入图片失败: {e}"


# ── 工具列表 ──────────────────────────────────────────────────────────────────

SCIENCE_TOOLS: list = [
    analyze_dataset,
    plot_chart,
    correlation_matrix,
    save_local_image_to_vault,
]
