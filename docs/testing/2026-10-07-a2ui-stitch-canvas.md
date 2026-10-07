# A2UI Stitch 中央画布验收记录

状态：**fixed-sample implemented**，真实生成质量仍为 **planned**。日期：2026-10-07。

## 范围

只改变 A2UI surface 的默认/technical 视觉形制与受控组件属性。窗口顶栏、侧栏、会话列表、输入框与状态栏不在本次实现中。设计稿内运行速度、组件计数等数字在固定样本中均为演示数据，不作为产品实时指标。

- 浅色：白色画布、浅灰网格、深绿交互色、青蓝信息色、三级文字灰阶。
- 深色：深蓝黑画布、亮绿与亮青交互/信息色、灰阶正文，分区另有琥珀与玫红点缀。
- 中央画布：01–04 分区与分隔线、分段 Tabs、三列单选矩阵、Chip/Stat/Progress 双区布局、DataTable。
- 受控契约：Row `layout`、Section `accent`、ChoiceGroup `variant`/`selected`/`descriptions`/`metrics`。均经 catalog 校验，未开放任意 CSS、HTML 或色号。

## 验证

- `pnpm --filter ui gen:themes`：20 套明暗色板对比度门禁通过，正文最低 4.53:1。
- `pnpm --filter ui exec tsc --noEmit`：通过。
- `pnpm --filter ui exec vitest run src/components/a2ui/A2uiSurface.test.tsx src/components/a2ui/themes/packs.test.ts`：48/48 通过。
- `PYTHONPATH=sidecar python -m pytest sidecar/tests/test_a2ui_contract.py -q`：52/52 通过。
- `pnpm --filter ui build`：通过。
- 浏览器 `a2ui-baseline.html?sample=cleanroom`：浅暗各在宽屏及 390px 宽度检查，移动宽度 `document.scrollWidth === innerWidth`；单选点击、数字键 `2`、Tabs 切换可用。
- Impeccable 检测：仅报告装饰性网格 advisory；这是设计稿明确使用的中央画布网格，保留在画布范围内。

## 待验证

真实 Tauri 会话里由模型生成同类结构的稳定性、L2 提交与快照重连仍需单独验证。表格筛选和行操作不在本次受控表格契约内。`features.json` 的相关 `passes` 保持原状态。
