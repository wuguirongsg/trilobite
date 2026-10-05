import { useState } from "react";
import { trialOptions, trialRows } from "./a2ui-daisy-fixture";

const priorityCount = trialRows.filter((row) => row[1] === "P0").length;

function Priority({ value }: { value: string }) {
  return <span className={`badge badge-sm ${value === "P0" ? "badge-primary" : value === "P1" ? "badge-outline" : "badge-ghost"}`}>{value}</span>;
}

function TaskTable({ composed }: { composed: boolean }) {
  return (
    <div className="trial-table-wrap">
      <table className={`table ${composed ? "table-zebra" : ""}`}>
        <caption>功能与验收重点</caption>
        <thead><tr><th scope="col">功能</th><th scope="col">优先级</th><th scope="col">主要卡点</th></tr></thead>
        <tbody>
          {trialRows.map(([name, priority, detail]) => (
            <tr key={name}>
              <td className="trial-task-name">{name}</td>
              <td><Priority value={priority} /></td>
              <td>{detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Choices({ composed }: { composed: boolean }) {
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <div className={composed ? "trial-choice-grid" : "trial-choice-list"} role="radiogroup" aria-label="下一步先做哪个">
      {trialOptions.map((option, index) => (
        <button
          key={option}
          type="button"
          className={`btn ${selected === option ? "btn-primary" : "btn-outline"} trial-choice`}
          role="radio"
          aria-checked={selected === option}
          onClick={() => setSelected(option)}
        >
          {composed && <span className="trial-choice-number">{String(index + 1).padStart(2, "0")}</span>}
          <span>{option}</span>
          {composed && <span className="trial-choice-arrow" aria-hidden>↗</span>}
        </button>
      ))}
    </div>
  );
}

function SkinView() {
  return (
    <article className="daisy-trial daisy-skin card bg-base-100 shadow-sm">
      <div className="card-body">
        <h1 className="card-title">A2UI Sprint 未收口项与下一步</h1>
        <p>本 Sprint 有 8 项待收口，其中 5 项需要在真实生成场景中验证。</p>
        <section>
          <h2>未收口项</h2>
          <p className="trial-subtitle">按优先级梳理</p>
          <TaskTable composed={false} />
        </section>
        <section>
          <h2>下一步先做哪个？</h2>
          <p className="trial-subtitle">点一项即可提交</p>
          <Choices composed={false} />
        </section>
      </div>
    </article>
  );
}

function ComposedView() {
  return (
    <article className="daisy-trial daisy-composed card bg-base-100 shadow-xl">
      <div className="card-body">
        <header className="trial-hero">
          <div className="trial-hero-copy">
            <span className="badge badge-primary badge-outline">SPRINT REVIEW</span>
            <h1>A2UI Sprint<br />未收口项与下一步</h1>
            <p>本 Sprint 有 8 项待收口，其中 5 项需要在真实生成场景中验证。</p>
          </div>
          <div className="stats trial-stats" aria-label="待收口概况">
            <div className="stat"><span className="stat-title">待收口</span><span className="stat-value">08</span><span className="stat-desc">项功能</span></div>
            <div className="stat"><span className="stat-title">优先处理</span><span className="stat-value">{String(priorityCount).padStart(2, "0")}</span><span className="stat-desc">项 P0</span></div>
          </div>
        </header>

        <section className="trial-composed-section">
          <div className="trial-section-head"><div><span className="trial-section-number">01 / REVIEW</span><h2>未收口项</h2></div><span className="badge badge-ghost">按优先级梳理</span></div>
          <TaskTable composed />
        </section>

        <section className="trial-composed-section trial-next-section">
          <div className="trial-section-head"><div><span className="trial-section-number">02 / DECIDE</span><h2>下一步先做哪个？</h2></div><span className="trial-section-aside">选择一个方向继续</span></div>
          <Choices composed />
        </section>
      </div>
    </article>
  );
}

export function DaisyDecisionView({ composed }: { composed: boolean }) {
  return composed ? <ComposedView /> : <SkinView />;
}
