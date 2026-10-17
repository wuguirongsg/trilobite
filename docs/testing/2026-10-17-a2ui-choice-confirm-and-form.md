# A2UI 单选显式确认 + Form 一次提交：实现与验证证据（2026-10-17）

关联需求：REQ-104（单选显式确认）、REQ-105（`Form` 表单容器）。
设计文档：`docs/design/2026-10-17-a2ui-choice-confirm-and-form.md`。
状态：**implemented（契约 / 前端 / lint / 自动化测试）**；真机观感与真实模型使用仍为 **experimental / 待用户验收**。

## 1. 改动清单

| 文件 | 改了什么 |
|---|---|
| `sidecar/tlb_agent/a2ui/catalog.py` | `ChoiceGroup` 新增 `submit(confirm\|instant)`、`name(1~40)`，`action` 由必填改可选；`TextField` 新增 `name`；新增 `Form(children!/action!/confirmLabel?)` |
| `sidecar/tlb_agent/a2ui/validator.py` | 新增跨属性校验：`submit="instant"` 只允许 `mode="single"` |
| `sidecar/tlb_agent/a2ui/lint.py` | 新增 design-lint **L7**（独立选择组缺 action / Form 无字段 / 字段缺重名 name / Form 嵌 Form = error；Form 内字段带 action / 字段数 > 8 = warn） |
| `sidecar/tlb_agent/a2ui/tools.py` | `render_ui` 描述改为「一屏多问用 `Form` 一次提交；单选默认要确认」 |
| `sidecar/skills/agent-generated-ui/SKILL.md` | 步骤 1、组件表（新增 `Form` 行）、编排规则 11、方案对比 / 选择表单（含 JSON 骨架）、决策页模板 行动区 |
| `ui/src/components/a2ui/components/choice.tsx` | 单选默认「选中 + 点确认」才提交；`submit="instant"` 保留旧行为；在 `Form` 内不再自己提交（只登记 `name` 与答案） |
| `ui/src/components/a2ui/components/form.tsx`（新增） | `A2uiForm` + `useA2uiFormField`（React Context 收口字段）；至少 1 个答案才可提交；多字段显示「已答 n/m」 |
| `ui/src/components/a2ui/components/primitives.tsx` | `TextField` 接入表单（`name` / `maxLength=200` / 随表单禁用） |
| `ui/src/components/a2ui/catalog.tsx` | 注册 `Form`（与 sidecar 白名单一致） |
| `ui/src/components/a2ui/submit.ts` | 新增 `A2UI_FORM_VALUE_MAX_CHARS = 200`（对齐 sidecar `MAX_CONTEXT_VALUE_LEN`） |
| 测试 | `sidecar/tests/test_a2ui_contract.py`、`test_a2ui_lint.py`、`ui/.../A2uiSurface.test.tsx`、`submit.test.ts` |
| 文档 | `docs/design/2026-09-30-...-m3.md`（§11.5 修订 + §11.6 + 组件表 21 种）、`docs/design/2026-10-07-a2ui-design-lint-rules.md`（L7） |

## 2. 验证证据（程序化，可复跑）

| 命令 | 结果 |
|---|---|
| `cd sidecar && ./.venv/bin/python3 -m pytest tests/test_a2ui_contract.py tests/test_a2ui_lint.py tests/test_a2ui_action.py tests/test_a2ui_submission.py -q` | **111 passed** |
| `PYTHONPATH=. sidecar/.venv/bin/python3 -m pytest sidecar/tests -q` | **1220 passed, 12 skipped, 2 failed**（两处见 §3） |
| `cd ui && npx vitest run src/components/a2ui` | **148 passed（11 files）** |
| `cd ui && npx vitest run` | **507 passed, 1 failed**（见 §3） |
| `cd ui && npx tsc --noEmit` | **0 错误**（无输出） |
| `cd ui && npm run build` | **✓ built in 45.17s** |

新增/更新的关键断言：

- 单选默认点选项**不提交**，点确认才提交，`context.selected = 该项文本`（并保留模型给的基线 `context`）；
- `submit="instant"` 时回到旧行为且不渲染确认按钮；
- `instant` + `multi` 被校验器拒绝；
- `Form` 内两组选择只提交**一次**，`componentId` 是 Form 自己，`context = {字段 name: 答案}`，**不带** `selected`；
- 未作答的字段不进 `context`；一个答案都没有时提交按钮禁用；
- 已提交过的表单/选择组保持禁用并写明原因；
- L7：独立选择组缺 `action`、`Form` 无字段、字段缺/重名 `name`、`Form` 嵌 `Form` 拦下；`Form` 内字段带 `action` 只提示；规范形状（Form 带 action + 字段唯一 name）**零误报**；
- lint 零误报基线（5 个固定样本）在新增 L7 后仍**一条 issue 都没有** —— 这也是「同屏 ≥2 个独立选择组就告警」被否决的依据。

## 3. 与本次改动无关的既有失败（已用 `git stash` 复核）

收起本次全部改动后，下面三处**同样失败**，因此不是本次引入：

| 测试 | 症状 |
|---|---|
| `sidecar/tests/test_shell_exec.py::test_background_descendants_are_cleaned_on_normal_exit` | 后台进程清理断言失败 |
| `sidecar/tests/test_vision_tool.py::test_read_file_redirects_image_to_read_image` | 期望提示里含 `read_image`，实际文案是"图片/文档使用对应工具"（文案与断言漂移） |
| `ui/src/components/sidebar/ProjectSwitcher.test.tsx` | `localStorage` 为 undefined（该测试文件本次未改动，单独跑仍失败） |

复核命令：`git stash push -q -- sidecar ui docs` → 跑上述用例 → `git stash pop`。

## 4. 未验证（须人工验收，执行者不宣布通过）

1. **真机观感**：需要重启 sidecar（Python 改动）并在 UI 侧构建/晋升新代际后，在应用窗口里实测单选确认与表单一次提交；本轮只做了 `npm run build`，**没有**在运行中的应用窗口验收。
2. **真实模型是否改用 `Form`**：技能与工具描述已更新，但"模型在一屏多问时主动用 Form"要靠真实对话观察。
3. **点击链路**：真机 `isTrusted` 点击（宿主输入管线）未跑，只跑了 jsdom 事件点击。
4. **旧快照兼容**：改动前生成的旧界面卡片（`mode="single"` 无 `submit`）现在会渲染出确认按钮——语义更安全，但观感与旧截图不同，未逐条回看历史会话。
