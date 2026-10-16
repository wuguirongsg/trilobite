# Tbrowser 启动恢复、设置与首页（experimental）

## implemented

- 默认恢复上次未关闭的标签：原顺序、激活位置、当前 URL；复用当前 CEF Profile。新标签始终打开 Tbrowser 首页，不再重复启动 URL 或测试页。
- 首页保留 T/地球品牌与绿色操作色，提供网址入口、启动方式摘要、设置入口。设置也可从原生状态菜单进入；已打开设置时复用该标签。
- 设置支持“恢复上次未关闭的标签页”和“打开新标签页”，显式保存，下次启动生效。保存/未保存/失败状态与实际持久化结果一致。
- 原生 Quit/关闭窗口先冻结标签快照，防止 CEF 销毁回调依次删除记录。显式关闭单个标签立即从快照移除；关闭最后一个标签保存空列表，下次回到首页。
- 导航/激活/关闭时更新本机 `cef-c0-profile/tbrowser-session.json`，原子替换、0600 文件权限；文件及 URL/数量有界，启动重新经过现有导航门禁。异常退出前已保存的记录仍可恢复。
- 首页与设置为固定本地文档，无远程资源或页面脚本；宿主注入状态同步，GET 意图要求精确源文档、主 frame、用户手势、无重定向，并在下一 UI task 再核对源页面。普通网站不能修改启动设置。

## 验证

- `cargo test --locked --offline --no-default-features`：54 library + 2 fixture = 56 passed。
- 工具栏/快照 JS：8 passed；bins 严格 Clippy、构建、重打包与 ad-hoc 签名通过。
- `scripts/probe-session-ui.py` 在独立临时 Profile 完整执行五轮启动：切换两种设置、保存后再次修改提示、关闭 C 排除、A/B 顺序和激活 A 恢复、原生 Quit exit 0、合成持久 Cookie 复用、强制退出后恢复 A、显式关闭末标签清空、空会话首页兜底。最终日志根 `tbrowser-session-ui-h5gh5mwt`；前一轮 `tbrowser-session-ui-p4xetaun` 同样通过恢复流程。
- 实际 CEF 内容在 1180×668、640×668 截图并检查无横向溢出：`output/playwright/tbrowser-{home,settings}-{1180,640}.png`。两页继承既有品牌；设计检测 exit 0，仅局部 token advisory。独立界面复核发现的保存提示问题已修复并补原生验证。
- 既有 `probe-autohide-ui.py` 在新首页下完整通过：滚轮收起、悬停展开、编辑保护、新标签/切换、关闭 stop/exit 0，日志 `tlb-cef-tab-ui-25aienjv`。原生菜单选择/真实键盘的既有人工验收项不在该探针自动通过范围内。
- 初始两轮测试驱动曾因宿主有意取消表单导航而等待超时；最终探针改用可信 CDP Input，不把这些导航误认为应提交的页面导航。

## 范围

恢复网页地址，不恢复 DOM、未提交表单、页内历史或滚动位置。旧版本退出前没有写入的标签无法追溯恢复；设置按当前浏览器 Profile 生效，不跨 Profile 合并。`TLB_CEF_URL` 显式启动覆盖优先于设置。Windows 尚未验收；本轮不改变现有 headed-browser features 的 passes。
