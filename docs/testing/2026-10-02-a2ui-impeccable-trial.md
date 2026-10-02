# Impeccable × A2UI 新闻预览试用

日期：2026-10-02。阶段：VERIFY。状态：已安装并试跑检测；A2UI 视觉改造尚未实施。

## 安装范围

- 从官方仓库 `pbakaus/impeccable` 的 `.agents/skills/impeccable` 安装到 Codex 个人技能目录 `~/.codex/skills/impeccable`，没有安装进 Trilobite 运行时或提交第三方技能文件到仓库。
- 校正启动脚本执行权限，并运行 `engine-probe` 初始化本机引擎缓存；输出为 `impeccable-engine 0.1.10`。随后使用默认缓存直接运行 `context` 成功。
- 未启用全局 Hook、自动改写或自动质量门禁。

## 固定样本试跑

目标为仓库已有的 `/a2ui-theme-preview.html?theme=editorial` 新闻预览。运行 `context --target ui/src/components/a2ui/components/editorial.tsx` 后，分别对 `ui/src/components/a2ui` 做源码扫描、对 Vite 渲染页做默认视口及 640×900 视口扫描。检测器有告警时退出码为 2。

| 扫描 | 结果 | 本仓核对 |
| --- | --- | --- |
| 源码 | 1 条：`side-tab` | `recipes.css:183` 的头条 `border-inline-start: 3px solid` 确实存在；与当前新闻页面偏重线框/装饰的观感相关，值得作为改版候选。 |
| 渲染页（默认与 640×900） | 均为 4 条：`side-tab`、`overused-font`、`layout-transition`、`nested-cards` | 页面扫描比源码扫描更能暴露实际组合形制。`nested-cards` 与外层 surface + 内层新闻卡片的层层底色/边框对应，需通过截图确认具体影响。 |
| 告警分类 | `overused-font`、`layout-transition` | `overused-font` 是整页的 Inter 比例启发式结果，中文使用回退字体且 editorial 标题有独立字体，不宜直接改字体。`layout-transition` 指向 `components/data.tsx` 的 Progress 宽度过渡，与新闻布局无关，应单独评估。 |

人工补充：`editorial.tsx` 仍直接展示 `safeLabel(props.time, 40)`，可能把 ISO 时间原样放到新闻元信息中；本次检测没有指出。检测器也无法判断图片与报道是否匹配、来源/时间/链接是否真实、头条与次条是否有足够的阅读层级。以上需要固定内容截图与真实生成样本核验。

## 结论与后续

Impeccable 对**发现前端反模式**有帮助，特别是扫描渲染页时；它不能单靠告警数提升生成界面的设计感。下一轮以同一新闻数据做候选版：降低头条左侧装饰线、减少容器嵌套、调整头条与次条的字体/底色/图片比例，并把发布时间格式化为可读形式。用宽窄、明暗截图比较，保留源链接和配图真实性验收；稳定后再考虑把针对性规则接入构建。此试用不改变 `features.json` 的通过状态。
