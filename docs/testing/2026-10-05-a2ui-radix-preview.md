# A2UI · Radix 交互基础件预览（2026-10-05）

状态：**implemented（组件切片） / experimental（视觉方案）**。生产 A2UI 的 Tabs、ChoiceGroup 单选与多选已接入 Radix Primitives；这不等于整体视觉质量或 V5 验收完成。

## 查看

在 `ui` 目录执行 `npm run dev`，打开 <http://127.0.0.1:31420/a2ui-radix-preview.html>。若改过依赖后页面空白，先重启旧 Vite 进程。预览数据是合成的 8 行任务、6 项单选和 3 项多选，不读取用户会话。点击只更新本页，不调用 Agent。

## 实现边界

- Tabs 使用 Radix Tabs，选择组单选使用 Toggle Group、多选使用 Checkbox；保持 A2UI JSON 契约、L1 本地页签和 L2 `selected` 提交载荷不变。
- 单选方向键只移动焦点；Space / Enter 激活选项后提交。多选先勾选、再确认。禁用、已提交与焦点状态仍可见。
- Radix 不提供成品视觉。紧凑的间距、描边、背景、选中态与字色由 `themes/recipes.css` 和既有主题令牌提供；DataTable、Section 等展示组件继续使用已有 React 渲染器。
- 已删除 daisyUI 依赖和试验实现；旧预览地址只保留跳转，避免已有浏览器标签失效。

## 验证

- `A2uiSurface.test.tsx` 34 项通过，包含单选立即提交、多选确认提交、已提交禁用、页签切换。
- 本地浏览器检查：窄视口下页签和选择项未溢出；方向键从首个单选移至第二项时不提交，空格激活第二项后显示已提交；多选两项后确认，显示相应选中值。

## 待完成

真实 Agent 模型生成、侧车提交、明暗主题组合与多种内容长度尚未按 V5 全链路验收。Radix 只解决组件交互语义，不会自动补足任务总览、新闻、实体条目等场景级构图。
