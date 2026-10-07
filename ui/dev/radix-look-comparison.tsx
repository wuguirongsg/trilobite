/** "官网观感"对照切片（开发期，不进生产构建）。
 *
 * 查询参数：`?appearance=light|dark`、`?lane=both|a2ui|radix`
 *
 * 左：现有 A2UI 目录渲染同一份内容（模型今天真能生成的形状）。
 * 右：手工受控构图 —— 自有 CSS + Radix 色阶变量，**不引 Themes 组件 CSS**。
 */
import { useEffect } from "react";
import { createRoot } from "react-dom/client";
import "../src/App.css";
import { A2uiSurfaceCard } from "../src/components/a2ui/A2uiSurface";
import { useSurfaceActionStore } from "../src/components/a2ui/submit";
import { useThemeStore } from "../src/stores/themeStore";
// 只引色阶（MIT，每标度约 1 KB），不引 @radix-ui/themes/styles.css
import "@radix-ui/colors/gray.css";
import "@radix-ui/colors/gray-dark.css";
import "@radix-ui/colors/blue.css";
import "@radix-ui/colors/blue-dark.css";
import "../src/components/a2ui/themes/fonts.css";
import "./radix-look-comparison.css";
import { a2uiLookSnapshot, notifyGroups, teamMembers } from "./radix-look-fixture";

const params = new URLSearchParams(location.search);
const appearance = params.get("appearance") === "dark" ? "dark" : "light";
const lane = params.get("lane") ?? "both";

document.documentElement.classList.toggle("dark", appearance === "dark");
useThemeStore.setState({ resolved: appearance });

/** 右侧：手工受控构图的成品样张（目标观感） */
function RadixLookPanel() {
  return (
    <div className="rl-panel">
      <section className="rl-card">
        <header className="rl-card-head">
          <h3>Your team</h3>
          <p>邀请并管理团队成员。</p>
        </header>

        <div className="rl-invite">
          <input className="rl-input" placeholder="邮箱地址" aria-label="邮箱地址" />
          <button type="button" className="rl-btn rl-btn-solid">邀请</button>
        </div>

        <ul className="rl-rows">
          {teamMembers.map((member) => (
            <li className="rl-row" key={member.email}>
              <span className={`rl-avatar rl-avatar-${member.tone}`} aria-hidden>{member.initial}</span>
              <span className="rl-row-name">{member.name}</span>
              <span className="rl-row-meta">{member.email}</span>
              <span className="rl-row-action" aria-hidden>⋯</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="rl-card">
        <header className="rl-card-head">
          <h3>Notifications</h3>
          <p>管理通知设置。</p>
        </header>
        {notifyGroups.map((group) => (
          <div className="rl-notify" key={group.title}>
            <div className="rl-notify-text">
              <h4>{group.title}</h4>
              <p>{group.description}</p>
            </div>
            <div className="rl-switches">
              {group.channels.map((channel) => (
                <div className="rl-switch-row" key={channel.label}>
                  <span
                    className={`rl-switch ${channel.on ? "is-on" : ""}`}
                    role="img"
                    aria-label={`${channel.label}${channel.on ? "已开启" : "已关闭"}`}
                  />
                  <span className="rl-switch-label">{channel.label}</span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </section>
    </div>
  );
}

function Comparison() {
  useEffect(() => {
    // 预览里让按钮可用（与既有 baseline 页同一做法），只为看形制
    useSurfaceActionStore.getState().setSubmit(() => {});
    return () => useSurfaceActionStore.getState().setSubmit(null);
  }, []);

  return (
    <div className="rl-root">
      {lane !== "radix" ? (
        <div className="rl-lane">
          <p className="rl-lane-label">现有 A2UI 目录（模型今天能生成的形状）</p>
          <A2uiSurfaceCard snapshot={a2uiLookSnapshot} />
        </div>
      ) : null}
      {lane !== "a2ui" ? (
        <div className="rl-lane">
          <p className="rl-lane-label">手工受控构图（自有 CSS + Radix 色阶，未引 Themes CSS）</p>
          <RadixLookPanel />
        </div>
      ) : null}
    </div>
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<Comparison />);
