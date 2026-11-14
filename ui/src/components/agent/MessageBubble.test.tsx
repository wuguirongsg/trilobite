import { describe, expect, it, beforeAll } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MessageBubble, formatMessageTime, messageDisplayTime } from "./MessageBubble";
import type { Message, ToolCall } from "./types";
import { useI18n } from "../../i18n";

// 测试环境无浏览器语言，默认落到 en-US；统一固定为 zh-CN，
// 使工具动作描述等断言稳定，贴合中文产品语境。
beforeAll(() => {
  useI18n.setState({ locale: "zh-CN" });
});

/**
 * 取出 ProcessFold 正文子树（data-process-body 对应的那个 div）。
 *
 * 折叠面板已从原生 `<details>` 改成受控容器（REQ-142：details 的开合无法做高度
 * 过渡），静态 HTML 输出是单行的，没有 `</details>` 这类现成边界，所以按
 * `<div` / `</div>` 配平扫描。用例数据里不含裸 `<div` 字面量，配平可靠。
 */
function parsePanelBody(html: string): string {
  const marker = html.indexOf("data-process-body");
  if (marker < 0) return "";
  const openAt = html.lastIndexOf("<div", marker);
  if (openAt < 0) return "";
  let depth = 1;
  let i = openAt + 4;
  while (i < html.length) {
    const nextOpen = html.indexOf("<div", i);
    const nextClose = html.indexOf("</div>", i);
    if (nextClose < 0) return "";
    if (nextOpen !== -1 && nextOpen < nextClose) {
      depth += 1;
      i = nextOpen + 4;
    } else {
      depth -= 1;
      i = nextClose + 6;
      if (depth === 0) return html.slice(openAt, i);
    }
  }
  return "";
}

function renderReflection(reflection: string): string {
  const message: Message = {
    role: "assistant",
    content: "",
    reflection,
  };
  return renderToStaticMarkup(<MessageBubble msg={message} />);
}

describe("MessageBubble task review", () => {
  it("shows the spoken script once available and hides pending formal progress", () => {
    const msg: Message = { role: "assistant", content: "结论", blocks: [
      { type: "commentary", text: "先定位完整 ID。", sourceSeq: 2, expressionPending: true },
      { type: "text", text: "结论" },
    ] };
    const pending = renderToStaticMarkup(<MessageBubble msg={msg} processLazy={false} />);
    expect(pending).not.toContain("先定位完整 ID。");
    expect(pending).not.toContain('aria-label="执行旁白"');
    msg.blocks = [{ type: "commentary", text: "先定位完整 ID。", sourceSeq: 2, expressionPending: true,
      spokenText: "好的，我看看这些任务。", tone: "自然" }, { type: "text", text: "结论" }];
    const spoken = renderToStaticMarkup(<MessageBubble msg={msg} processLazy={false} />);
    expect(spoken).toContain("好的，我看看这些任务。");
    expect(spoken).not.toContain("先定位完整 ID。");
  });
  it("renders public commentary as plain timeline text outside reasoning", () => {
    const html = renderToStaticMarkup(<MessageBubble processLazy={false} msg={{ role: "assistant", content: "结论",
      blocks: [{ type: "commentary", text: "我先核对配置。" }, { type: "text", text: "结论" }] }} />);
    expect(html).toContain('aria-label="执行旁白"');
    expect(html).toContain("我先核对配置。");
    // 旁白是纯时间线文本，不会被包进「思考过程」那种推理块
    expect(html).not.toContain("思考过程");
  });
  it("renders a passed review as a collapsed compact status", () => {
    const html = renderReflection(
      "任务复盘通过：已对照用户目标检查，本轮交付未发现明显缺口。",
    );

    expect(html).toContain("<details");
    expect(html).not.toContain("<details open");
    expect(html).toContain("任务复盘通过");
    expect(html).toContain("本轮交付未发现明显缺口");
  });

  it("keeps an incomplete review expanded", () => {
    const html = renderReflection("任务复盘发现缺口：尚未保存笔记");

    expect(html).not.toContain("<details");
    expect(html).toContain("任务复盘发现缺口");
    expect(html).toContain("尚未保存笔记");
  });
});

describe("MessageBubble project binding suggestion", () => {
  it("renders a confirmation card without claiming the project is already bound", () => {
    const html = renderToStaticMarkup(<MessageBubble msg={{
      role: "assistant",
      content: "",
      messageId: "assistant-1",
      projectBindingSuggestion: {
        projectId: "project-1",
        title: "Trilobite",
        kind: "code",
        goal: "Improve project scope",
        status: "active",
        stage: "development",
        reason: "用户要求修改该项目。",
      },
    }} />);

    expect(html).toContain("建议绑定项目：Trilobite");
    expect(html).toContain("绑定此项目");
    expect(html).not.toContain("已绑定到项目");
  });

  it("renders project choices for an unbound file request", () => {
    const html = renderToStaticMarkup(<MessageBubble msg={{
      role: "assistant",
      content: "请先选择项目。",
      messageId: "assistant-2",
      projectBindingSelection: {
        reason: "要读取项目文件，请先选择要绑定的项目。",
        projects: [{
          projectId: "project-1",
          title: "Trilobite",
          kind: "code",
          goal: "Improve project scope",
          status: "active",
          stage: "development",
        }],
      },
    }} />);

    expect(html).toContain("请选择要绑定的项目");
    expect(html).toContain("Trilobite");
    expect(html).toContain("要读取项目文件");
  });
});

describe("MessageBubble deep analysis", () => {
  it("renders the dedicated dynamic plan card instead of the generic tool block", () => {
    const message: Message = {
      role: "assistant",
      content: "分析结论",
      toolCalls: [
        { name: "run_deep_analysis", input: {}, output: "{}", status: "done" },
      ],
      deepAnalysis: [
        {
          runId: "da-visible",
          method: "systems_thinking",
          status: "partial",
          stages: [
            { id: "boundary", title: "划定系统边界", status: "completed" },
            { id: "loops", title: "识别反馈回路", status: "error", error: "阶段超时" },
          ],
          summary: "已完成部分分析",
          stopReason: "stage_timeout",
        },
      ],
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);

    expect(html).toContain("深度分析 · 系统思考");
    expect(html).toContain("划定系统边界");
    expect(html).toContain("部分完成");
    expect(html).not.toContain("run_deep_analysis");
  });

  it("renders supporting lenses badges and lens outputs segregated from primary method", () => {
    const message: Message = {
      role: "assistant",
      content: "分析结论",
      toolCalls: [
        { name: "run_deep_analysis", input: {}, output: "{}", status: "done" },
      ],
      deepAnalysis: [
        {
          runId: "da-lenses",
          method: "critical_thinking",
          methodDisplayName: "批判性思维",
          supportingLenses: ["steelman", "premortem"],
          status: "completed",
          stages: [
            {
              id: "audit",
              title: "主张审查与综合",
              status: "completed",
              lensRequirements: [
                { lens_id: "steelman", hook: "claim_review", instructions: "钢人化" },
                { lens_id: "premortem", hook: "risk_review", instructions: "失败预演" },
              ],
            },
          ],
          summary: "全量论证审查完毕",
          lensOutputs: {
            steelman: {
              strongest_interpretation: "该方案在局部环节提效明确",
              key_counterexamples: ["跨部门协作成为新瓶颈"],
              conclusion_adjustment_space: "应缩小提效范围定义",
            },
            premortem: {
              failure_scenarios: ["系统在极端高并发下发生级联雪崩"],
              hidden_triggers: ["历史遗留锁未设置超时"],
              preventive_safeguards: ["增加读写分离与超时熔断"],
            },
          },
        },
      ],
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);

    expect(html).toContain("深度分析 · 主方法：批判性思维");
    expect(html).toContain("辅助视角：钢人化、失败预演");
    expect(html).toContain("+钢人化");
    expect(html).toContain("+失败预演");
    expect(html).toContain("辅助视角输出");
    expect(html).toContain("钢人化视角");
    expect(html).toContain("最强合理解释：");
    expect(html).toContain("该方案在局部环节提效明确");
    expect(html).toContain("失败预演视角");
    expect(html).toContain("失败情景：");
    expect(html).toContain("系统在极端高并发下发生级联雪崩");
  });
});

describe("MessageBubble inference status", () => {
  it("shows the effective effort and a fallback marker", () => {
    const message: Message = {
      role: "assistant",
      content: "回答",
      inference: {
        provider: "anthropic",
        model: "claude-sonnet-4-6",
        requested_effort: "max",
        effective_effort: "provider_default",
        stream_visibility: "summary",
        warnings: ["不支持 max，已回退"],
      },
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);

    expect(html).toContain("推理：provider_default");
    expect(html).toContain("已回退");
    expect(html).toContain("不支持 max，已回退");
  });

  it("does not label a parameter warning as an effort fallback", () => {
    const message: Message = {
      role: "assistant",
      content: "回答",
      inference: {
        provider: "deepseek",
        model: "deepseek-v4-flash",
        requested_effort: "max",
        effective_effort: "max",
        stream_visibility: "full",
        warnings: ["DeepSeek 深度思考模式下 temperature 由模型管理，已忽略自定义值"],
      },
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);

    expect(html).toContain("推理：max");
    expect(html).toContain("参数提示");
    expect(html).not.toContain("已回退");
  });
});

describe("MessageBubble world grounding", () => {
  it("lists offered observation titles and urls", () => {
    const message: Message = {
      role: "assistant",
      content: "回答",
      worldGrounding: {
        offered: true,
        silent: false,
        facts: [
          {
            summary: "[ai/Hacker News AI] Anthropic proves theorems",
            url: "https://example.com/a",
            topic_id: "ai",
          },
        ],
      },
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);
    expect(html).toContain("当下世界");
    expect(html).toContain("提供了 1 条观察");
    expect(html).toContain("Anthropic proves theorems");
    expect(html).toContain("https://example.com/a");
  });

  it("shows an explicit miss when no collected observation matched", () => {
    const message: Message = {
      role: "assistant",
      content: "回答",
      worldGrounding: {
        offered: false,
        silent: false,
        facts: [],
      },
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);
    expect(html).toContain("当下世界");
    expect(html).toContain("未匹配到相关采集观察");
  });

  it("hides grounding on local tasks", () => {
    const message: Message = {
      role: "assistant",
      content: "回答",
      worldGrounding: {
        offered: false,
        silent: true,
        facts: [],
      },
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);
    expect(html).not.toContain("当下世界");
  });
});

describe("MessageBubble mermaid", () => {
  it("renders a mermaid fence as a diagram slot instead of a raw code block", () => {
    const message: Message = {
      role: "assistant",
      content: "```mermaid\ngraph TD\n  A[基础模型] --> B[垂直 Agent]\n```",
    };
    const html = renderToStaticMarkup(<MessageBubble msg={message} />);
    expect(html).toContain("mermaid");
    expect(html).toContain("渲染中");
    expect(html).not.toContain("```mermaid");
  });
});

describe("MessageBubble timeline", () => {
  const planSnapshot = (completed: boolean) => ({
    id: "plan-1",
    title: "调研方案",
    goal: "写对比",
    rationale: "",
    mode: "mixed" as const,
    status: completed ? "completed" as const : "ready" as const,
    context_scope: {},
    steps: [
      {
        id: "s1",
        index: 1,
        title: "检索资料",
        description: "搜索来源",
        status: completed ? "completed" as const : "pending" as const,
        artifact_refs: [],
        created_at: 1,
        updated_at: 1,
      },
    ],
    artifacts: [],
    created_at: 1,
    updated_at: 1,
  });

  it("folds the process into one panel and keeps plan then text in block order", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        processLazy={false}
        msg={{
          role: "assistant",
          content: "最终结论",
          thought: "旧字段不应单独成块",
          toolCalls: [{ name: "list_dir", input: {}, output: "[]", status: "done" }],
          blocks: [
            { type: "thought", text: "先看目录" },
            { type: "tool", tool: { name: "list_dir", input: { path: "." }, output: "[]", status: "done" } },
            { type: "thought", text: "可以建计划了" },
            { type: "tool", tool: { name: "create_plan", input: {}, output: '{"plan_id":"plan-1"}', status: "done" } },
            { type: "plan", planId: "plan-1", snapshot: planSnapshot(false) },
            { type: "text", text: "请确认后开始" },
          ],
        }}
      />,
    );
    expect(html).toContain("执行过程");
    // REQ-142：面板改为受控折叠容器，收起状态用 aria-expanded 表达
    expect(html).toContain('aria-expanded="false"');
    // 面板头部会把摘要再写一遍（也含工具名），块顺序只在面板正文里比较
    const panelBody = parsePanelBody(html);
    const thought1 = panelBody.indexOf("先看目录");
    const tool = panelBody.indexOf("list_dir");
    const thought2 = panelBody.indexOf("可以建计划了");
    expect(thought1).toBeGreaterThan(-1);
    expect(tool).toBeGreaterThan(thought1);
    expect(thought2).toBeGreaterThan(tool);
    // 计划卡与正文留在面板外，位置仍按原始块顺序
    expect(panelBody).not.toContain("调研方案");
    expect(panelBody).not.toContain("请确认后开始");
    const plan = html.indexOf("调研方案");
    const text = html.indexOf("请确认后开始");
    expect(text).toBeGreaterThan(plan);
    expect(html).not.toContain("旧字段不应单独成块");
    expect(html).toContain("回复确认后开始");
    expect(html).not.toContain("create_plan");
  });

  it("keeps collapsed process bodies unmounted by default", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "最终结论",
          blocks: [
            { type: "thought", text: "先看目录" },
            { type: "tool", tool: { name: "list_dir", input: { path: "." }, output: "[]", status: "done" } },
            { type: "text", text: "请确认后开始" },
          ],
        }}
      />,
    );
    expect(html).toContain("执行过程");
    expect(html).toContain('aria-expanded="false"');
    // 收起态不挂载正文（REQ-242）：长会话里每轮的工具卡与思考都不该进 DOM。
    expect(parsePanelBody(html)).not.toContain("先看目录");
    expect(html).not.toContain("先看目录");
  });

  it("renders analysis checkpoint after thought and hides the checkpoint tool chip", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        processLazy={false}
        msg={{
          role: "assistant",
          content: "结论在正文",
          blocks: [
            { type: "thought", text: "先核对重试" },
            {
              type: "tool",
              tool: {
                name: "submit_analysis_checkpoint",
                input: {},
                output: '{"ok":true,"checkpoint_id":"ck-1"}',
                status: "done",
              },
            },
            {
              type: "analysis",
              snapshot: {
                checkpointId: "ck-1",
                method: "systems_thinking",
                conclusion: "重试放大了排队",
                claims: [{ text: "p99 与重试同向上升", kind: "fact" }],
                evidence: [],
                objections: [],
                unresolvedQuestions: [],
                uncoveredSteps: [],
              },
            },
            { type: "text", text: "结论在正文" },
          ],
        }}
      />,
    );
    expect(html).toContain("先核对重试");
    expect(html).toContain("重试放大了排队");
    expect(html).toContain("系统思考");
    expect(html).toContain("事实");
    expect(html).not.toContain("submit_analysis_checkpoint");
  });

  it("renders analysis outline steps and hides the outline tool chip", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "",
          blocks: [
            {
              type: "tool",
              tool: {
                name: "submit_analysis_outline",
                input: {},
                output: '{"ok":true,"outline_id":"ol-1"}',
                status: "done",
              },
            },
            {
              type: "analysis_outline",
              snapshot: {
                outlineId: "ol-1",
                method: "systems_thinking",
                title: "重试延迟",
                completed: 1,
                total: 2,
                steps: [
                  { id: "s1", title: "界定系统", status: "completed", summary: "客户端重试与队列" },
                  { id: "s2", title: "对打假设", status: "pending", purpose: "竞争性解释" },
                ],
              },
            },
          ],
        }}
      />,
    );
    expect(html).toContain("分析方向");
    expect(html).toContain("界定系统");
    expect(html).toContain("对打假设");
    expect(html).not.toContain("submit_analysis_outline");
  });

  it("freezes earlier plan snapshots when a later snapshot is complete", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "",
          blocks: [
            { type: "plan", planId: "plan-1", snapshot: planSnapshot(false) },
            { type: "plan", planId: "plan-1", snapshot: planSnapshot(true) },
          ],
        }}
      />,
    );
    expect(html).toContain("检索资料");
    expect((html.match(/调研方案/g) ?? []).length).toBe(2);
    expect(html).toContain("0/1");
    expect(html).toContain("1/1");
  });

  it("keeps the bucket layout when blocks are missing", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "正文",
          thought: "分桶思考",
          toolCalls: [{ name: "read_file", input: { path: "a.md" }, output: "x", status: "done" }],
        }}
      />,
    );
    const tool = html.indexOf("read_file");
    const thought = html.indexOf("分桶思考");
    const text = html.indexOf("正文");
    expect(tool).toBeGreaterThan(-1);
    expect(thought).toBeGreaterThan(tool);
    expect(text).toBeGreaterThan(thought);
  });

  it("shows a first-sentence preview on collapsed thought headers", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        processLazy={false}
        msg={{
          role: "assistant",
          content: "",
          blocks: [
            { type: "thought", text: "先核对工具注册表。然后再读实现。" },
          ],
        }}
      />,
    );
    expect(html).toContain("先核对工具注册表。");
    expect(html).toContain("✦");
    expect(html).not.toContain("INTENT_OBSERVATION");
  });

  it("collapses consecutive tool calls into a counted summary", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        processLazy={false}
        msg={{
          role: "assistant",
          content: "",
          blocks: [
            { type: "tool", tool: { name: "read_file", input: { path: "a.md" }, output: "a", status: "done" } },
            { type: "tool", tool: { name: "read_file", input: { path: "b.md" }, output: "b", status: "done" } },
            { type: "tool", tool: { name: "read_file", input: { path: "c.md" }, output: "c", status: "done" } },
          ],
        }}
      />,
    );
    expect(html).toContain("read_file ×3");
    expect(html).toContain("3 次");
  });
});

describe("MessageBubble meta bar", () => {
  it("shows copy action for messages with content", () => {
    const html = renderToStaticMarkup(
      <MessageBubble msg={{ role: "assistant", content: "分析结论" }} />,
    );
    expect(html).toMatch(/复制|Copy/);
  });

  it("shows formatted time when createdAt is set", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "user",
          content: "你好",
          createdAt: Date.UTC(2026, 7, 1, 13, 4),
        }}
      />,
    );
    expect(html).toMatch(/复制|Copy/);
    expect(html).toMatch(/8月1日|Aug 1|8\/1/);
  });

  it("hides copy when there is no message text", () => {
    const html = renderToStaticMarkup(
      <MessageBubble msg={{ role: "assistant", content: "", reflection: "任务复盘通过：ok" }} />,
    );
    expect(html).not.toMatch(/aria-label="(?:复制|Copy)"/);
  });
});

describe("messageDisplayTime", () => {
  it("prefers completedAt for assistant replies", () => {
    expect(messageDisplayTime({
      role: "assistant",
      createdAt: Date.UTC(2026, 7, 1, 5, 0),
      completedAt: Date.UTC(2026, 7, 1, 5, 7),
    })).toBe(Date.UTC(2026, 7, 1, 5, 7));
  });

  it("falls back to createdAt for assistant messages without completedAt", () => {
    const createdAt = Date.UTC(2026, 7, 1, 5, 0);
    expect(messageDisplayTime({ role: "assistant", createdAt })).toBe(createdAt);
  });

  it("keeps createdAt for user messages even if completedAt is present", () => {
    const createdAt = Date.UTC(2026, 7, 1, 5, 0);
    expect(messageDisplayTime({
      role: "user",
      createdAt,
      completedAt: Date.UTC(2026, 7, 1, 5, 7),
    })).toBe(createdAt);
  });

  it("returns undefined when neither timestamp exists", () => {
    expect(messageDisplayTime({ role: "assistant" })).toBeUndefined();
  });

  it("shows completedAt on the assistant bubble", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "分析结论",
          createdAt: Date.UTC(2026, 7, 1, 13, 4),
          completedAt: Date.UTC(2026, 7, 1, 13, 9),
        }}
      />,
    );
    // 显示 13:09（完成）而非 13:04（开始）
    expect(html).toContain("09:09");
    expect(html).not.toContain("09:04");
  });
});

describe("ToolCallBlock purpose", () => {
  function renderTool(input: Record<string, unknown>): string {
    const message: Message = {
      role: "assistant",
      content: "",
      toolCalls: [
        { name: "shell_exec", input, output: "ok", status: "done" },
      ],
    };
    return renderToStaticMarkup(<MessageBubble msg={message} />);
  }

  it("prefixes the action title with purpose when present", () => {
    const html = renderTool({ command: "pnpm test", purpose: "重跑后端测试" });
    expect(html).toContain("重跑后端测试");
    expect(html).toContain("·");
  });

  it("falls back to the static action title without purpose", () => {
    const html = renderTool({ command: "pnpm test" });
    expect(html).not.toContain("重跑后端测试");
  });

  it("ignores a non-string or blank purpose", () => {
    const html = renderTool({ command: "pnpm test", purpose: "   " });
    // 回退到静态文案：不得出现「用途 · 动作」拼接形式
    expect(html).not.toMatch(/·\s*执行shell命令/);
  });

  it("shows the action description without any status prefix when done", () => {
    const html = renderTool({ command: "pnpm test" });
    // 标题应显示动作描述，且不再拼接「已完成：」等状态前缀
    expect(html).toContain("执行shell命令");
    expect(html).not.toContain("已完成：");
    expect(html).not.toContain("正在");
  });
});

describe("ToolCallBlock action mapping", () => {
  function renderNamed(name: string, status: "done" | "error" | "running" = "done"): string {
    const message: Message = {
      role: "assistant",
      content: "",
      toolCalls: [{ name, input: {}, output: "ok", status }],
    };
    return renderToStaticMarkup(<MessageBubble msg={message} />);
  }

  it("renders a Chinese action description for a previously unmapped tool", () => {
    const html = renderNamed("append_dev_log");
    expect(html).toContain("记录开发日志");
  });

  it("renders a Chinese action description for a read tool", () => {
    expect(renderNamed("read_file")).toContain("读取文件");
    expect(renderNamed("list_dir")).toContain("浏览目录");
  });

  it("describes companion tools and render_ui using shared localized metadata", () => {
    expect(renderNamed("goal_source_variant")).toContain("管理隔离源码候选");
    expect(renderNamed("goal_source_variant")).toContain("获批后应用或回退");
    expect(renderNamed("goal_change_proposal")).toContain("管理变更提案");
    expect(renderNamed("goal_work_ledger")).toContain("管理目标工作账本");
    expect(renderNamed("companion_task_status")).toContain("查看 A 任务进展");
    expect(renderNamed("render_ui")).toContain("展示交互界面");
  });

  it("still renders the state badge on the right", () => {
    // 状态由右侧胶囊表达，与标题解耦
    expect(renderNamed("append_dev_log", "done")).toContain("已完成");
    expect(renderNamed("append_dev_log", "error")).toContain("失败");
  });
});

describe("ToolCallBlock title layout", () => {
  function renderOne(tc: ToolCall): string {
    const message: Message = { role: "assistant", content: "", toolCalls: [tc] };
    return renderToStaticMarkup(<MessageBubble msg={message} />);
  }

  it("puts the execution description before the tool name", () => {
    const html = renderOne({
      name: "shell_exec",
      input: { command: "pnpm test", purpose: "重跑后端测试" },
      output: "ok",
      status: "done",
    });
    expect(html.indexOf("重跑后端测试")).toBeGreaterThanOrEqual(0);
    // 只比较标题行里的可见文本节点；button 的 title 属性也含工具名，会干扰顺序判断
    expect(html.indexOf("重跑后端测试")).toBeLessThan(html.indexOf(">shell_exec<"));
  });

  it("renders the tool name as a de-emphasized suffix", () => {
    const html = renderOne({ name: "shell_exec", input: { command: "pnpm test" }, output: "ok", status: "done" });
    // 工具名不再用 font-semibold 抢注意力，改为浅灰小字后缀
    expect(html).not.toContain("text-on-surface-variant/60 shrink-0 font-semibold");
    expect(html).toContain("text-[10px] text-on-surface-variant/40 font-mono");
  });

  it("leads file edits with the action description, then path, then tool name", () => {
    const html = renderOne({
      name: "edit_file",
      input: {},
      output: "ok",
      status: "done",
      display: {
        files: [
          {
            path: "sidecar/tlb_agent/memory/event_capture.py",
            added: 5,
            removed: 0,
            hunks: [],
            truncated: false,
            omitted_hunks: 0,
            omitted_lines: 0,
            full_cover: false,
          },
        ],
      },
    });
    const description = html.indexOf("编辑文件");
    const path = html.indexOf("sidecar/tlb_agent/memory/event_capture.py");
    const toolName = html.indexOf(">edit_file<");
    expect(description).toBeGreaterThanOrEqual(0);
    expect(description).toBeLessThan(path);
    expect(path).toBeLessThan(toolName);
  });
});

describe("ToolCallBlock visible browser intent", () => {
  function renderBrowser(input: Record<string, unknown>): string {
    return renderToStaticMarkup(<MessageBubble msg={{
      role: "assistant", content: "",
      toolCalls: [{ name: "visible_browser", input, output: "ok", status: "done" }],
    }} />);
  }

  it("shows the model's action intent when supplied", () => {
    expect(renderBrowser({ action: "click", selector: "#orders", purpose: "点击订单列表" }))
      .toContain("点击订单列表 · 操作可见浏览器");
  });

  it("describes older calls from their safe action parameters", () => {
    const html = renderBrowser({ action: "open", url: "https://shop.example/orders?token=private" });
    expect(html).toContain("打开 shop.example/orders");
    expect(html).not.toContain("token=private");
    expect(renderBrowser({ action: "click", selector: "#orders" })).toContain("点击 #orders");
    expect(renderBrowser({ action: "observe" })).toContain("读取当前页面");
  });

  it("does not put field values or scripts in the collapsed title", () => {
    expect(renderBrowser({ action: "fill", selector: "#search", text: "secret-value" }))
      .toContain("在 #search 输入内容");
    expect(renderBrowser({ action: "evaluate", script: "window.secretValue" }))
      .toContain("执行页面脚本");
  });
});

describe("formatMessageTime", () => {
  it("uses clock time for the same day", () => {
    const now = Date.UTC(2026, 8, 14, 15, 0);
    const label = formatMessageTime(Date.UTC(2026, 8, 14, 13, 4), "en-US", now);
    expect(label).toMatch(/1:04|13:04|9:04|09:04/);
  });

  it("includes the date on a different day", () => {
    const now = Date.UTC(2026, 8, 14, 15, 0);
    const label = formatMessageTime(Date.UTC(2026, 7, 1, 5, 4), "en-US", now);
    expect(label).toMatch(/Aug/);
  });
});


describe("MessageBubble process fold", () => {
  const planSnapshot = {
    id: "plan-1",
    title: "调研方案",
    goal: "写对比",
    rationale: "",
    mode: "mixed" as const,
    status: "ready" as const,
    context_scope: {},
    steps: [
      {
        id: "s1",
        index: 1,
        title: "检索资料",
        description: "搜索来源",
        status: "pending" as const,
        artifact_refs: [],
        created_at: 1,
        updated_at: 1,
      },
    ],
    artifacts: [],
    created_at: 1,
    updated_at: 1,
  };

  it("folds reasoning, narration and tool calls into one collapsed panel", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        processLazy={false}
        msg={{
          role: "assistant",
          content: "最终结论",
          blocks: [
            { type: "commentary", text: "我先读配置。", spokenText: "我先读配置。" },
            { type: "thought", text: "先看目录" },
            { type: "tool", tool: { name: "read_file", input: { path: "ui/package.json" }, output: "{}", status: "done" } },
            { type: "thought", text: "再核对文案" },
            { type: "tool", tool: { name: "read_file", input: { path: "ui/src/i18n/locales/zh-CN.json" }, output: "{}", status: "done" } },
            { type: "text", text: "最终结论" },
          ],
        }}
      />,
    );
    expect(html).toContain("执行过程");
    expect(html).toContain("read_file ×2");
    expect(html).toContain("ui/package.json");
    expect(html).toContain('aria-expanded="false"');
    const panelBody = parsePanelBody(html);
    expect(panelBody).toContain("我先读配置。");
    expect(panelBody).toContain("再核对文案");
    expect(panelBody).not.toContain("最终结论");
  });

  it("keeps the live timeline unfolded while the turn is still streaming", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "",
          streaming: true,
          blocks: [
            { type: "thought", text: "先看目录" },
            { type: "tool", tool: { name: "read_file", input: { path: "ui/package.json" }, output: "{}", status: "done" } },
          ],
        }}
      />,
    );
    expect(html).not.toContain("执行过程");
    expect(html).toContain("先看目录");
    expect(html).toContain("read_file");
  });

  it("leaves plan cards and the final answer outside the panel", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "",
          blocks: [
            { type: "thought", text: "先看目录" },
            { type: "tool", tool: { name: "create_plan", input: {}, output: '{"plan_id":"plan-1"}', status: "done" } },
            { type: "plan", planId: "plan-1", snapshot: planSnapshot },
            { type: "text", text: "请确认后开始" },
          ],
        }}
      />,
    );
    expect(html).toContain("执行过程");
    // 计划卡不属于过程，连同它顶替掉的 create_plan 一起留在面板外
    expect(html).not.toContain("create_plan");
    const panelBody = parsePanelBody(html);
    expect(panelBody).not.toContain("调研方案");
    expect(panelBody).not.toContain("请确认后开始");
  });

  it("does not fold a message whose lifecycle tool became a card", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "",
          blocks: [
            {
              type: "tool",
              tool: { name: "submit_analysis_outline", input: {}, output: '{"ok":true,"outline_id":"ol-1"}', status: "done" },
            },
            {
              type: "analysis_outline",
              snapshot: {
                outlineId: "ol-1",
                method: "systems_thinking",
                title: "重试延迟",
                completed: 1,
                total: 2,
                steps: [
                  { id: "s1", title: "界定系统", status: "completed", summary: "客户端重试与队列" },
                  { id: "s2", title: "对打假设", status: "pending", purpose: "竞争性解释" },
                ],
              },
            },
          ],
        }}
      />,
    );
    expect(html).not.toContain("执行过程");
    expect(html).toContain("分析方向");
    expect(html).not.toContain("submit_analysis_outline");
  });

  it("keeps the panel folded when a tool errored but still flags the failure", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "结论",
          blocks: [
            { type: "thought", text: "跑一下类型检查" },
            { type: "tool", tool: { name: "shell_exec", input: { command: "npx tsc --noEmit" }, output: "boom", status: "error" } },
          ],
        }}
      />,
    );
    // 收口后一律收起：失败靠徽标暴露，而不是把整段过程摊开。
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain("1 个工具报错");
    expect(html).toContain("npx tsc --noEmit");
  });

  it("keeps the panel folded and labels a stopped turn", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "结论\n\n_已停止执行。_",
          blocks: [
            { type: "thought", text: "先看目录" },
            { type: "tool", tool: { name: "list_dir", input: { path: "." }, output: "[]", status: "done" } },
          ],
        }}
      />,
    );
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain("执行被停止");
  });
});


describe("MessageBubble artifacts panel", () => {
  function writeBlock(path: string, added: number) {
    return {
      type: "tool" as const,
      tool: {
        name: "edit_file",
        input: { path },
        output: "ok",
        status: "done" as const,
        display: {
          files: [
            {
              path,
              added,
              removed: 0,
              hunks: [
                {
                  header: "@@ -1 +1 @@",
                  lines: [{ kind: "add" as const, text: "新增行", old_no: null, new_no: 1 }],
                },
              ],
              truncated: false,
              omitted_hunks: 0,
              omitted_lines: 0,
              full_cover: false,
            },
          ],
        },
      },
    };
  }

  it("lists this turn's changed files after the process panel", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "结论",
          blocks: [
            { type: "thought", text: "先读文件" },
            writeBlock("ui/src/a.ts", 41),
            { type: "text", text: "结论" },
          ],
        }}
      />,
    );
    expect(html).toContain("本轮改动 1 个文件");
    expect(html).toContain("ui/src/a.ts");
    expect(html).toContain("+41");
    // 产物属于结果，落在过程折叠面板之外。
    expect(html.indexOf("本轮改动")).toBeGreaterThan(html.indexOf("</details>"));
  });

  it("keeps the artifacts panel hidden while streaming", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "",
          streaming: true,
          blocks: [writeBlock("ui/src/a.ts", 41)],
        }}
      />,
    );
    expect(html).not.toContain("本轮改动");
  });

  it("renders no artifacts panel when no file changed", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "结论",
          blocks: [{ type: "thought", text: "先看目录" }, { type: "text", text: "结论" }],
        }}
      />,
    );
    expect(html).not.toContain("本轮改动");
  });
});
