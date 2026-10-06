/** R1 试点 · Portal 探针（开发期，不进生产构建）。
 *
 * 方案 §3 要求「实际生产接入前须审查弹出层 Portal」。这里只回答一个问题：
 * 如果以后采用 Themes 的浮层组件（Select/Dialog/Tooltip…），它们挂到哪里、
 * 还在不在 `.radix-themes` 的作用域内（即还能不能拿到 `--accent-*` / `--gray-*`）。
 *
 * 结论由 `tmp/r1_portal_probe.py` 读取 DOM 得出，不看文档猜测。
 */
import { createRoot } from "react-dom/client";
import { Select, Theme } from "@radix-ui/themes";
import "@radix-ui/themes/styles.css";

function PortalProbe() {
  return (
    <Theme appearance="light" accentColor="grass" grayColor="sage" className="portal-probe-theme">
      <div id="inside-theme" style={{ padding: 24 }}>
        <p>Theme 作用域内的标记元素（用于对照变量是否可继承）。</p>
        <Select.Root defaultValue="a" defaultOpen>
          <Select.Trigger aria-label="探针选择" />
          <Select.Content>
            <Select.Item value="a">选项 A</Select.Item>
            <Select.Item value="b">选项 B</Select.Item>
          </Select.Content>
        </Select.Root>
      </div>
    </Theme>
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<PortalProbe />);
