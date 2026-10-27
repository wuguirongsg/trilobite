# 伙伴工具名称与设置清单

日期：2026-10-27。状态：implemented（工具展示信息和只读目录）；自主执行、A2UI回传等原有实验能力状态不变。

修复工具卡片重复显示英文ID、设置清单遗漏按会话挂载工具的问题。复用同一套中英文名称与用途文案，保留英文ID用于核对；执行卡片悬停可查看完整用途。

设置 → 工具新增“伙伴 B 专用工具”，列出：

| ID | 名称 |
| --- | --- |
| companion_task_status | 查看 A 任务进展 |
| companion_task_revise | 调整 A 任务指令 |
| goal_work_ledger | 管理目标工作账本 |
| goal_procedure | 管理目标工作流程 |
| goal_change_proposal | 管理变更提案 |
| goal_source_variant | 管理隔离源码候选 |
| inspect_project | 查看项目概况 |
| switch_project | 切换工作项目 |
| read_project_file | 读取项目文件（兼容） |

每项显示用途及适用上下文。目标工具只在B目标会话挂载，源码候选的准备/写入要求自主B执行轮次；兼容文件入口提示改用switch_project后read_file。目录查询不实例化需要读取真实B数据库的工具，不授予执行权限。

新增“项目发现与历史对话”分组，收录共享的list_projects、suggest_project_binding、search_conversation_history、read_conversation_history。render_ui仍在核心目录，名称补为“展示交互界面”，说明卡片、图表、表单用途与交互能力条件。

验证：工具目录7项、消息与伙伴展示55项通过；TypeScript和生产构建通过；impeccable检测无新增问题。Playwright使用模拟目录核对9项及执行卡片的中文名称/用途提示，1440与1024宽度无横向溢出。预览不连接真实sidecar、不执行工具；截图保存在本地忽略目录output/playwright/companion-tool-*.png，不替代原生主题验收。

完整重启应用使新sidecar目录生效，再进入设置 → 工具查看。旧执行记录也会按工具ID使用新显示文案，无需清除历史。
