/* No library-specific APIs or privileged host access. Loaded only in the sandbox. */
(() => {
  let port, registration, resolveConnection, activeController, disposed = false, stateSeq = 0;
  const connected = new Promise(resolve => { resolveConnection = resolve; });
  const plain = value => JSON.parse(JSON.stringify(value));
  const send = message => { if (!disposed && port) port.postMessage(message); };
  const nextFrame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const snapshot = () => registration?.serialize ? plain(registration.serialize()) : {};
  // 页面常在自己的 action.run 里调用 changed() 通知界面刷新；此时 abort 掉正在执行的那次操作
  // 会立刻抛出 AbortError，把一次正常落子/重置判成失败。只有外部中断才取消执行中的控制器。
  const abortActive = () => { if (!activeController?.executing) activeController?.abort(); };
  window.addEventListener("message", event => {
    if (port || event.source !== parent || event.data?.type !== "presentation-bootstrap" || !event.ports[0]) return;
    port = event.ports[0];
    window.Presentation.initialState = plain(event.data.initial_state || {});
    window.Presentation.appearance = plain(event.data.appearance || {});
    port.onmessage = async ({ data }) => {
      if (disposed || !data || typeof data.id !== "string") return;
      try {
        let result;
        if (data.action === "theme") {
          for (const [key, value] of Object.entries(data.args || {})) {
            if (/^(background|foreground|muted|surface|border|primary|error)$/.test(key) && typeof value === "string" && value.length < 100)
              document.documentElement.style.setProperty(`--presentation-${key}`, value);
          }
          if (data.args?.color_mode === "dark" || data.args?.color_mode === "light") {
            window.Presentation.appearance.color_mode = data.args.color_mode;
            registration?.appearance?.(window.Presentation.appearance);
          }
          result = {};
        } else if (data.action === "inspect") {
          result = { state: snapshot(), state_seq: stateSeq, actions: Object.fromEntries(
            Object.entries(registration?.actions || {}).map(([key, value]) => [key, value.inputSchema])) };
        } else if (data.action === "restore") {
          activeController?.abort();
          if (!registration?.restore) throw Error("state_restore_unavailable");
          await registration.restore(plain(data.args)); stateSeq++;
          await nextFrame(); result = { state: snapshot(), state_seq: stateSeq };
        } else if (data.action === "suspend" || data.action === "dispose") {
          activeController?.abort();
          await registration?.[data.action]?.(); result = {};
        } else if (data.action === "cancel") {
          if (activeController?.requestId === data.args?.request_id) activeController.abort();
          result = {};
        } else {
          if (data.expected_state_seq !== stateSeq) throw Error("state_changed");
          const action = registration?.actions?.[data.action];
          if (!action || typeof action.run !== "function") throw Error("action_unavailable");
          const controller = new AbortController();
          activeController = controller;
          controller.requestId = data.id;
          controller.executing = true;
          try {
            await action.run(plain(data.args), { signal: controller.signal });
            controller.signal.throwIfAborted();
            await nextFrame();
            controller.signal.throwIfAborted();
          } finally { controller.executing = false; }
          stateSeq++; result = { state: snapshot(), state_seq: stateSeq };
        }
        send({ type: "receipt", id: data.id, ok: true, ...result });
        if (data.action === "dispose") { disposed = true; port.close(); }
      } catch (error) { send({ type: "receipt", id: data.id, ok: false, error: String(error).slice(0, 300) }); }
      finally { if (activeController?.requestId === data.id) activeController = null; }
    };
    resolveConnection(window.Presentation);
  });
  window.Presentation = {
    connect: () => connected,
    register: value => {
      if (registration || !value || typeof value.serialize !== "function") throw Error("invalid_registration");
      registration = value;
    },
    ready: async (info = {}) => {
      await connected; await nextFrame();
      send({ type: "ready", summary: String(info.summary || "").slice(0, 300), state: snapshot(), state_seq: stateSeq,
        actions: Object.fromEntries(Object.entries(registration?.actions || {}).map(([key, value]) => [key, value.inputSchema])) });
    },
    changed: () => { abortActive(); stateSeq++; send({ type: "state", state: snapshot(), state_seq: stateSeq }); },
    invalidate: () => { abortActive(); stateSeq++; send({type: "state", state: snapshot(), state_seq: stateSeq, transient: true}); },
    event: (name, value) => send({ type: "interaction", name: String(name).slice(0, 60), value: plain(value) })
  };
})();
