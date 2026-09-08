import type { MermaidLook, MermaidTheme } from "../../stores/diagramStyleStore";

let mermaidPromise: Promise<typeof import("mermaid")["default"]> | null = null;
let renderQueue: Promise<void> = Promise.resolve();
let lastInitKey = "";

function cleanupMermaidRenderArtifacts(id: string, container?: HTMLElement) {
  container?.remove();
  document.getElementById(id)?.remove();
  document.getElementById(`d${id}`)?.remove();
}

function formatMermaidError(error: unknown): string {
  const message = error instanceof Error ? error.message : String(error);
  return message
    .replace(/^Error:\s*/i, "")
    .split("\n")
    .map((line) => line.trim())
    .find(Boolean) ?? "Mermaid syntax error";
}

function getMermaid() {
  if (!mermaidPromise) {
    mermaidPromise = import("mermaid").then(({ default: mermaid }) => mermaid);
  }
  return mermaidPromise;
}

export function renderDiagram(
  code: string,
  theme: MermaidTheme,
  look: MermaidLook,
  dark: boolean,
): Promise<string> {
  return new Promise((resolve, reject) => {
    renderQueue = renderQueue
      .catch(() => undefined)
      .then(async () => {
        let scratch: HTMLDivElement | undefined;
        let id = "";
        try {
          const mermaid = await getMermaid();
          const initKey = `${theme}-${dark}-${look}`;
          if (initKey !== lastInitKey) {
            mermaid.initialize({
              startOnLoad: false,
              securityLevel: "loose",
              theme: theme === "system" ? (dark ? "dark" : "neutral") : theme,
              look,
            });
            lastInitKey = initKey;
          }
          await mermaid.parse(code, { suppressErrors: false });
          id = `mermaid-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
          scratch = document.createElement("div");
          scratch.setAttribute("aria-hidden", "true");
          scratch.style.cssText = "position:absolute;left:-10000px;top:-10000px;width:0;height:0;overflow:hidden;";
          document.body.appendChild(scratch);
          const { svg } = await mermaid.render(id, code, scratch);
          resolve(svg);
        } catch (error) {
          reject(new Error(formatMermaidError(error)));
        } finally {
          if (id) cleanupMermaidRenderArtifacts(id, scratch);
          else scratch?.remove();
        }
      });
  });
}
