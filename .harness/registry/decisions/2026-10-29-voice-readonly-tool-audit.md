# 实时语音复用现有只读工具：能力审计

日期：2026-10-29。阶段：DESIGN / 代码静态核对。状态：proposed；本轮未修改运行代码、未验收真实网络。

## 用户约束与结论

用户指出普通输入框中的智能体已有联网取证能力，要求优先复用工具库，不先增加新闻/天气专用工具或更换搜索供应商。此约束修正上一轮将专用数据源提前的建议。

确认普通聊天 full 工具构造使用 `_BASE_TOOLS + ALWAYS_ON_EXTRA + 按需包 + 会话工具`，另有 light/tiny、allowlist、浏览器专用模式等限制；不能声称每个文字聊天模式都有全部工具。当前语音 `voice/read_tools.py:ARGUMENTS` 只挂六种查询及 query_status/cancel_query，联网仅 web_search。现有搜索返回标题、摘要、URL；普通工具库另有 fetch_webpage、playwright_browse、fetch_json 等后续读取手段。缺少这条链路是确定的能力差异，尚不能据此证明所有检索质量问题都来自缺工具。

## 第一批：补齐联网读取（planned）

| 现有工具 | 作用 | 适用及边界 |
|---|---|---|
| fetch_webpage | 抽取网页正文并转 Markdown | 默认用于打开搜索命中的详情页；已有正文提取、静态抓取和隐身渲染降级。仍需语音侧 URL、输出、超时约束。 |
| playwright_browse | 独立无头 Chromium 打开 URL、提取页面文本，可等待选择器 | 用于动态页面或抓取失败后的回退；工具只传固定 get_content 动作，不能传 click/fill/evaluate。需浏览器运行时可用，成本高于普通抓取。 |
| fetch_json | 公开 HTTP(S) JSON GET、TTL 缓存、来源和 fetched_at | 复用现有通用数据源；只能使用有依据的真实接口地址，不能编造天气接口。缓存是本地基础设施写入，不是修改用户业务数据。已有 URL/DNS 预检，但不代表完整 SSRF 防护，重定向/连接也需统一核对。 |
| fetch_article_previews | 批量读新闻页面声明的标题、站点、发布时间、配图地址（最多8个URL） | 辅助核对新闻时效；不返回新闻全文，发布时间可能为空，不能替代 fetch_webpage；语音不必读取图片本体。 |

建议工具选择：web_search 找到相关详情链接 → fetch_webpage 核对正文 → 需要时 playwright_browse 渲染；明确存在结构化接口时 fetch_json。新闻可辅以 previews 核对发布时间。不是每次串行调用四个工具，也不把搜索摘要或网站首页当成已核实事实。天气必须匹配用户指定城市及日期；城市未知先澄清。

## 整体工具库分层盘点

以下是可复用候选和接入条件，不代表已经开放给语音。

| 类别 | 工具/范围 | 建议 |
|---|---|---|
| 现有六种查询 | list_dir、read_file、search_files、web_search、current_time、readonly_shell | 已有语音适配，保留；read_text/filesystem_read/list 与其重叠，不额外暴露绕过范围检查的入口。 |
| 计算与应用感知 | calculator、get_app_state、get_app_config | 可补；应用工具已有脱敏契约，按需取必要字段。calculator 加表达式长度/计算资源限制，不把字符白名单视为资源预算。 |
| 文档/图像读取 | read_pdf、read_word、read_excel、read_pptx、read_image | 有价值的下一批；复用解析但必须套当前项目/获准文件范围、大小和分页限制。原工具返回全文，不能直接原样挂入；Excel 实现走 openpyxl，不能凭文档字符串承诺旧 .xls 可用；read_image 会额外调用视觉模型。 |
| 工作区语义与离线知识 | search_workspace_semantic、search_local_kb、read_local_kb_article | 可补；前者依赖索引并需核对当前项目，后者需已有 ZIM 书库；索引不可用时回退现有文件工具，不原地反复等待。 |
| 项目状态/工程记录 | get_project_workspace_summary、get_project_map、search_dev_log、search_project_items、read_project_items、get_project_whiteboard_flow；list_projects、inspect_project、read_project_file | 适合回答“项目进展/需求/任务/材料”；需通过可信项目绑定和对应角色工厂筛选，不把全局 B 身份给语音，也不开放 switch_project。 |
| 历史/长期记忆 | recall、search_conversation_history、read_conversation_history | 符合 V05，读取可复用；绑定语音对应的真实项目/历史范围。现有历史工具项目解析失败可返回 None（不过滤），不能直接把随机语音 session 当历史会话传入。remember 是写入，另行处理。 |
| 浏览器当前页面观察 | browser_observe；browser_act 的 read；browser_tabs 的 list | 有条件接入，分别包装为只能观察/读取/列标签的窄入口；保留宿主接管与隐私门禁。browser_act 的其他动作、browser_tabs 的其他动作不可一并暴露。 |
| 持久可见浏览器 | visible_browser、browser_workflow | 混合导航/交互/脚本/流程状态，不能整套标只读；当前查公开新闻天气优先独立 playwright_browse，无需操作用户正在看的页面。 |
| 专项搜索 | search_arxiv、search_github、search_wikipedia；search_datacite、search_openalex、search_semantic_scholar、search_crossref、search_europe_pmc、get_world_bank_indicator；search_image | 按场景选择性补齐；学术工具包有 save_data_file 写入，media 包有生成能力，不能整包开放。 |
| 用户数据库 | list_databases、get_database_schema、query_database | 可按需接三项只读适配，保留 Host SQL 限制与数据范围，限制行数/时长；不加载整包的建库/建表/行写入。 |
| 日志/任务观察 | read_logs、check_job、companion_task_status | 可用但需各自范围与脱敏；check_job 不是语音 query_status 的替代品。companion_task_status 原为 B 查看 A 的绑定工具，不能直接冒充“语音查整个 B 状态”，须 V06 桥接。 |
| 技能 | list_skills、load_skill | 可作为按需能力说明读取；不允许通过技能文字扩张固定工具白名单。create_skill_tool/edit_skill_tool/load_tool_pack 不应作为本批只读通道。 |
| 设备感知 | capture_screen、inspect_screen、capture_camera、inspect_camera | 保留现有明确请求/授权边界，不能仅因不修改文件就默认开放；与本轮公开网页查询无关。 |
| 通用执行与分析 | shell_exec/global、curl_fetch、wget_download、python_repl、start_python_job；solve_with_z3/ortools/openspiel 及异步启动；analyze_dataset、plot_chart、correlation_matrix | 通用脚本、网络命令、求解代码或分析工具不能仅按名称判只读；保留固定 readonly_shell；本轮不接。 |
| 写入、生成与控制 | write/edit/filesystem_write、save_data_file、记忆写入、数据库写入、生成图/视频/TikZ、save_local_image_to_vault、kill_job、项目变更、应用导航、计划/分析检查点/A2UI、B派发修订暂停、目标账本/流程/提案/源码候选 | 不属于本批只读查询。混合 read/write 的目标工具必须分动作审查；B委托/状态管理按 V06 独立接入，不能通过“补工具”进入目标自驱对话。 |

## 接入方式与验证要求（planned）

复用现有工具实现，不导入整个普通聊天 ReAct 或完整工具库。每个新增工具有严格 schema，通过已有独立 QueryJob 执行，延续“插话停止当前回答、查询继续；明确取消才取消查询”的规则。

网络适配需统一核对 URL/跳转/资源加载，限长、有界超时、返回来源/抓取时间/明确失败状态。原工具部分用字符串承载错误，语音层须识别失败，不能把“进程正常返回”当成取证成功。fetch_json 缓存状态与时效也应进入结果。网页内容仅作为证据，不能当作工具指令。

浏览器查询只回收自己拥有的进程/上下文，不杀用户现有浏览器。现有 worker 极简环境需补必要的运行时发现与白名单配置，不能为复用而继承所有环境凭据。进程30秒总预算与浏览器原有30秒导航/额外等待不自动匹配，需明确统一 deadline。

最低验收：普通页面正文、动态正文、JSON 来源与缓存、新闻日期缺失、无正文/登录墙失败；再测连续两问、插话续行、明确取消与浏览器进程清理。真实新闻/天气需实际网络核实；第一批工具具备不等于任意站点都可读。

## 核对来源

- sidecar/tlb_agent/tools/{registry,catalog,tool_packs}.py：核心、条件和按需包目录。
- sidecar/tlb_agent/agents/research_agent.py：_build_full_parent_tools、档位/请求限制、基础工具。
- sidecar/tlb_agent/voice/read_tools.py：语音白名单、范围与 worker 边界。
- tools/{crawler,browser,browser_cef,visible_browser,browser_workflow,datasource,article_preview}.py：联网与浏览器具体契约。
- tools/{documents,vision,project_tools,conversation_memory,memory_tools,knowledge_base,database,app_control}.py：资料与上下文候选。

本轮只做静态能力盘点与方案记录，未改 Sprint/features、未执行真实 B 任务，未修改运行代码；现有实验功能完成状态不变。
