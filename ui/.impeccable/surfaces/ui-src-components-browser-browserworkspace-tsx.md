---
version: 1
slug: "ui-src-components-browser-browserworkspace-tsx"
primary_target: "ui/src/components/browser/BrowserWorkspace.tsx"
related_targets: ["ui/src/components/browser/browserWorkspace.css","ui/src/browser-main.tsx"]
---

# 手动浏览器独立窗口

Operate；用户已确认 macOS 优先、Trilobite 内置独立窗口，首轮只显示浏览器并手动操作。实施与验收见仓库 `docs/design/2026-10-10-browser-prototype-tasks.md`；功能状态只见 `.harness/state/features.json`。本 brief 不另存完成状态。

不接入 Agent，不调用模型，不使用用户账户；右侧明确显示未接入说明。文件上传与 1688 登录兼容性未验收，不把普通网页加载当作兼容证据。完整的协作与隐私闸门留待后续任务。

## Direction contract

THESIS：真实网页优先，不用镜像或假的 Agent 操作充当完成。

OWN-WORLD：沿用已有 `--ink-*` 语义色、系统字体、现有图标与按钮尺度；不改变全局视觉系统。

STORY：主界面打开独立窗口，在地址栏导航；“用户操作”和“Agent 尚未接入”说明谁在操作、内容是否发送给模型。

FIRST VIEWPORT：顶端紧凑工具栏；左侧真实网页占主体，右侧窄说明区；错误提示置于工具栏下面，不覆盖原生网页。原生窗口最小 820×560，不另设计移动端。

FORM：用户指定的左网页右对话结构，首轮右侧为未接入说明；精准增量扩展，无 concept seed、无 approved comp、不设置长期构建偏好。

FINISH：unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance。本轮不新增视觉世界或 shipping raster；普通扩展不重写全局 DESIGN.md。
