// Loaded only by the isolated native smoke example, never the product window.
(async () => {
  const invoke = window.__TAURI_INTERNALS__.invoke;
  try {
    const { terminalSessions: service } = await import(__SOURCE_URL__);
    const wait = async (test, label) => {
      const until = Date.now() + 15000;
      while (!test()) {
        if (Date.now() > until) throw new Error(`timeout: ${label}; ${service.state().error}`);
        await new Promise(resolve => setTimeout(resolve, 50));
      }
    };
    const text = tab => {
      const buffer = tab.term.buffer.active;
      return Array.from({ length: buffer.length }, (_, i) => buffer.getLine(i)?.translateToString(true) ?? "").join("\n");
    };
    await wait(() => service.state().tabs.length === 1, "initial real PTY");
    const first = service.state().tabs[0];
    service.input(first, new TextEncoder().encode("printf 'TLB_%s\\n' NATIVE_OK\r"));
    await wait(() => text(first).includes("TLB_NATIVE_OK"), "native binary channel and xterm parse");
    await service.create();
    await wait(() => service.state().tabs.length === 2, "two live tabs");
    await service.control(first.info.session_id, "agent");
    await new Promise(resolve => setTimeout(resolve, 200));
    const epoch = first.info.epoch;
    await invoke("smoke_agent_send", { sessionId: first.info.session_id, epoch, actionId: "smoke-1", data: "printf 'AGENT_%s\\n' SAME_PTY\r" });
    await wait(() => text(first).includes("AGENT_SAME_PTY"), "agent writes inactive fixed target");
    service.input(first, new TextEncoder().encode("printf 'HUMAN_%s\\n' TAKEOVER\r"));
    await wait(() => first.info.control === "human" && text(first).includes("HUMAN_TAKEOVER"), "manual takeover");
    let fenced = false;
    try { await invoke("smoke_agent_send", { sessionId: first.info.session_id, epoch, actionId: "smoke-stale", data: "echo MUST_NOT_RUN\r" }); }
    catch { fenced = true; }
    if (!fenced) throw new Error("stale agent input was not fenced");
    service.activate(first.info.session_id);
    await invoke("smoke_report", { report: { ok: true, native: true, real_pty: true, tabs: 2, renderer: first.renderer, same_session: true, inactive_target: true, takeover_fenced: fenced, screen_cols: first.term.cols, screen_rows: first.term.rows, error: service.state().error } });
  } catch (error) {
    await invoke("smoke_report", { report: { ok: false, error: String(error), stack: error?.stack } });
  }
})();
