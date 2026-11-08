---
name: data-analysis
description: "数据分析 统计分析 画图表 数据探索 CSV JSON Excel pandas matplotlib 相关性 When user asks to analyze datasets, run statistics, create charts, explore data, compute correlations."
version: "1.0.0"
---
## 研究数据分析能力

你的数据分析工具集包含两部分：

### 专用数据分析工具（需在 Settings 中启用「科学数据分析工具」）

以下工具依赖 pandas / numpy / matplotlib，仅在用户启用后可用。如工具返回"未安装"提示，告知用户去 Settings 安装依赖。

- **`analyze_dataset`** — 加载 CSV/JSON/Excel 数据集（≤10k 行），返回描述性统计：行数、列名与类型、缺失值、数值列统计（均值/标准差/分位数）、分类列唯一值分布
- **`plot_chart`** — 从数据集生成 matplotlib 图表并保存为 PNG 到 vault `.inknote/assets/`。支持 line / bar / scatter / histogram / box 五种类型；返回 `markdown_path` 与可直接粘贴的 Markdown 图片片段。`folder` 参数需与 `create_note` 保持一致
- **`correlation_matrix`** — 计算数据集所有数值列之间的相关性矩阵，识别变量间的线性关系强度

> 使用建议：先用 `analyze_dataset` 了解数据结构，再用 `plot_chart` 或 `correlation_matrix` 可视化关键发现。`plot_chart` 返回的 `markdown_path` 必须原样写入笔记图片引用，不要自行编造路径。`analyze_dataset` 返回的类型信息和缺失值统计能帮你决定用哪几列绘图。

### python_repl 自定义分析（两种模式）

`python_repl` 工具可在沙箱中执行 Python 代码（10s 超时，输出被捕获返回）。根据科学工具是否启用，有两种使用模式：

**模式 1：科学工具已启用 → 直接 import pandas / numpy / matplotlib**（推荐）

如果上述专用工具已可用（即 Settings 中已启用「科学数据分析工具」），你可以在 `python_repl` 中直接导入科学计算栈，进行任意自定义分析，不必局限于上述三个固定工具：

```python
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# 读取数据，支持 CSV/JSON/Excel
df = pd.read_csv("agent-scratch/data/xxx.csv")

# 任意分析：groupby、pivot、时间序列、缺失值处理、合并多个数据源等
result = df.groupby("category")["value"].agg(["mean", "std", "count"])

# 自定义图表（比 plot_chart 更灵活）— 保存后须通过 host save_asset 或 plot_chart 获取 markdown_path
fig, axes = plt.subplots(1, 2, figsize=(12, 5))
df.plot(kind="bar", ax=axes[0], title="柱状图")
df.plot(kind="scatter", x="col_a", y="col_b", ax=axes[1])
# 不要手写 assets/xxx.png；优先使用 plot_chart，或在 python_repl 中调用 host_client.save_asset

print(result)  # print() 输出会返回给用户
```

适用场景：多步数据清洗、分组聚合、多面板图表、统计检验（scipy 如已安装）、跨文件合并分析——任何专用工具覆盖不到的灵活需求。

> ⚠️ 10s 超时限制，超大数据集应先用 `analyze_dataset` 预览再针对性分析。不能通过 `pip install` 安装额外包。图表保存路径使用相对路径（相对于 sidecar 工作目录）。

**模式 2：科学工具未启用 → 仅用标准库**（始终可用）

`python_repl` 预装了 json / csv / statistics / collections 等 Python 标准库：

1. 用 `search_academic(query, source="datacite")` 或 `source="openalex"` 找到目标数据集
2. 用 `save_data_file` 下载数据到 agent-scratch/data/ 目录
3. 用 python_repl 读取并分析：
   - CSV：`csv.DictReader` → `statistics.mean/median/stdev` → print()
   - JSON：`json.loads` → `Counter` 频次 / `sorted` 排序
4. 用 `create_note` 整理为结构化 Markdown 笔记（含数据来源 DOI）

**禁止**：在 python_repl 中对 >10MB 文件全量加载
