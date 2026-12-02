# 语音 PPT 翻页与演讲失败排查

状态：FIX implemented；真实 PPT 浏览器控制验证通过，真实模型、麦克风、原生窗口和扬声器组合验收待完成。版本 0.4.137 → 0.4.138，features.json 不变。

## 现场证据

只读核对开发数据根 `~/.trilobite-dev/memory/events-v1/voice-turns.jsonl`，语音段 `7e9d697542c248d3af627d81a6463924`：

- 2026-12-02 20:59（Asia/Shanghai），轮次 `f0270cce-a90d-4c0c-b629-b2deb060da7c` 打开 `output/trilobite-launch-deck.pptx` 后调用 `document_control(show_page, page=1)`；随后试图用 `speak_text(segment_id=open-fail-1)` 说明翻页失败，被 `navigation_not_completed` 拦截。
- 21:00 轮次 `05b3ace0-0b6e-46a2-9f21-6e3affdb6fe3` 再次调用 `show_page(1)`；用户随后说“等一下”。
- 会话工具轨迹里的 `status=running` 只是异步任务已提交，不证明页面已经翻到。历史工具输出有长度截断，不能单凭该条记录还原最终 Host 回执；截图提供了明确的“渲染器无页数”拒绝说明。
- 此前 `current-sprint.md` 记录的 2026-11-11 PPT 操作成功反馈属于 MCP 驱动外部 WPS；本次走内置工作区 `document.control`，执行链不同。

## 根因

1. **把统一类型声明当成具体渲染器能力。** 本地 `@file-viewer/renderer-pptx` 3.1.2 没有注册分页 provider，只提供缩放/滚动及内部放映按钮。通用 `applyViewState({page})` 忽略 page；统一类型中的可选 `page/pageCount` 不能证明 PPTX 实现了它。自建 PresentationOverlay 也依赖同一接口，无法补足该能力。
2. **已有修补仍未接到真实状态。** `getApi()` 返回通用 file-viewer API，不是闭包内的 PptxViewer，不含拟读取的 `slideCount/viewer.slideCount`。真实放映层在 viewer 的 Shadow DOM 中，普通 `document.querySelector` 看不到它。仅发按键、等待固定时间也不能证明到页；退出重进还会保留上次页号。
3. **失败播报与依赖页面的讲稿混在同一屏障。** 导航失败后，`speak_text` 直接触发 speech_incomplete 并退出，即使文本是在解释失败，也被拦住，无法根据失败回执重新规划。

## 修复

- 新增 `pptxSlideshow.ts`，把 3.1.2 的 DOM 桥集中封装：穿透当前 viewer 的 Shadow DOM；仅在解析完成后从真实 slide slots 读取总页数；读取放映计数器和实际 slide 确认到页；向当前放映层发送带 composed 的按键。
- show_page/present/next/prev 走原渲染器放映；从预览直接翻页也走同一路径。跳页先 Home 再逐页确认；越界拒绝，末页返回 boundary，未确认的放映拒绝成功回执。翻页回执带实际页号、总页数与当前页文字。
- 挂载时句柄可能早于外层 React ref 与 Shadow DOM 到达；后续读取状态时补接各根的 MutationObserver，并在卸载时释放，手动翻页也同步文档页号。
- 导航失败仍丢弃依赖页面的讲稿及本批预生成动作；把失败回执交回模型下一轮，允许说明失败或重新操作。没有绕过真实播放确认或在失败后继续播放旧讲稿。
- 更正 `documentControl.ts` 中把类型声明误当实现的能力说明。

## 验证

离线回归：

```sh
pnpm --dir ui exec vitest run src/lib/pptxSlideshow.test.ts src/lib/documentControl.test.ts src/lib/appActions.test.ts src/components/workspace/DocumentPreview.test.tsx
sidecar/.venv/bin/python -m pytest sidecar/tests/test_voice_speech_tool.py sidecar/tests/test_voice_app_tools.py sidecar/tests/test_app_control_contract.py -q
pnpm --dir ui exec tsc --noEmit
pnpm version:check
pnpm --dir ui build
```

前端 46 passed；后端 55 passed；TypeScript 与版本校验通过。前端工具条测试的简化 FileViewer 替身有既有 ref 警告，后端有既有 Starlette 弃用警告。

真实浏览器：使用 Playwright CLI、独立 Vite 31429 端口，挂载实际 DocumentPreview、FileViewer 与 executeAppAction；仅替换工作区文件字节读取，读取同一份约 4 MB、11 页的 `output/trilobite-launch-deck.pptx`。没有替换 PPTX 解析器、worker、渲染器或放映事件处理。临时测试页、服务器和浏览器已清理。

- 实际 pageCount=11，show_page(1) 返回 completed 与第一页文字。
- 连续 next 完成 1–11 页，每次回执页码、放映计数器及应用状态一致，每页均取得文字。文本长度依次为 187/94/142/107/90/98/133/111/159/99/38 字符。
- prev、show_page(11)、末页 next 不越界、exit_present、退出重进第一页、show_page(12) 拒绝均通过。
- 从预览直接 next 到第二页，以及 present(page=3) 返回实际第三页文字均通过。
- 截图：`output/playwright/pptx-control-last-slide.png`，可见最后一页及 11/11 计数。

边界：浏览器验证不等于真实模型主动选对工具，也不等于 Tauri 原生 WebView、麦克风与扬声器整场演讲验收。DOM 桥依赖当前安装的 3.1.2 结构；升级渲染器时需重跑真实 PPT 验证。正在运行的应用不会自动重载 Python 模块；应使用新 UI 构建并完整重启应用和 sidecar，再以“打开这份 PPT，从第一页逐页演讲”验证。
