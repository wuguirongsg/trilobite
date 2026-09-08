import type { D2Layout, D2Output, D2Theme } from "../../stores/diagramStyleStore";

let d2Promise: Promise<import("@terrastruct/d2").D2> | null = null;
let renderQueue: Promise<void> = Promise.resolve();

function getD2() {
  if (!d2Promise) {
    d2Promise = import("@terrastruct/d2").then(({ D2 }) => new D2());
  }
  return d2Promise;
}

function sanitizeSvg(svg: string): string {
  const document = new DOMParser().parseFromString(svg, "image/svg+xml");
  document.querySelectorAll("script, foreignObject").forEach((node) => node.remove());
  document.querySelectorAll("*").forEach((node) => {
    for (const attribute of Array.from(node.attributes)) {
      const name = attribute.name.toLowerCase();
      const value = attribute.value.trim().toLowerCase();
      if (name.startsWith("on") || value.startsWith("javascript:")) {
        node.removeAttribute(attribute.name);
      }
      if ((name === "href" || name === "xlink:href") && /^(https?:)?\/\//.test(value)) {
        node.removeAttribute(attribute.name);
      }
    }
  });
  const root = document.documentElement;
  if (root.nodeName !== "svg") return "";
  const viewBox = root.getAttribute("viewBox")?.trim().split(/\s+/).map(Number);
  if (viewBox?.length === 4 && viewBox[2] > 0 && viewBox[3] > 0) {
    root.setAttribute("style", `width:${Math.round(viewBox[2])}px;max-width:100%;height:auto;display:block`);
  }
  return root.outerHTML;
}

export interface D2RenderConfig {
  output: D2Output;
  theme: D2Theme;
  lightThemeID: number;
  darkThemeID: number;
  sketch: boolean;
  layout: D2Layout;
}

export interface D2RenderResult {
  kind: "svg" | "ascii";
  content: string;
}

export function renderD2(
  code: string,
  salt: string,
  dark: boolean,
  config: D2RenderConfig,
): Promise<D2RenderResult> {
  return new Promise((resolve, reject) => {
    renderQueue = renderQueue
      .catch(() => undefined)
      .then(async () => {
        try {
          const d2 = await getD2();
          const ascii = config.output !== "svg";
          const themeID = config.theme === "system"
            ? dark ? config.darkThemeID : config.lightThemeID
            : config.theme;
          const compileOptions = {
            layout: ascii ? ("elk" as const) : config.layout,
            themeID,
            darkThemeID: config.theme === "system" ? config.darkThemeID : undefined,
            sketch: !ascii && config.sketch,
            ascii,
            asciiMode: config.output === "ascii-standard" ? ("standard" as const) : ("extended" as const),
            pad: 24,
            center: true,
            salt,
            noXMLTag: true,
          };
          const result = await d2.compile({
            fs: { index: code },
            inputPath: "index",
            options: compileOptions,
          });
          const output = await d2.render(result.diagram, {
            ...result.renderOptions,
            ...compileOptions,
          });
          resolve({
            kind: ascii ? "ascii" : "svg",
            content: ascii ? output.trimEnd() : sanitizeSvg(output),
          });
        } catch (error) {
          reject(error);
        }
      });
  });
}
