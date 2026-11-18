import React from "react";
import { createRoot } from "react-dom/client";
import "@excalidraw/excalidraw/index.css";
import { Excalidraw, CaptureUpdateAction, convertToExcalidrawElements, FONT_FAMILY } from "@excalidraw/excalidraw";

const runtime = await Presentation.connect();
const node = document.getElementById("editor");
const root = createRoot(node);
const idSchema = {type: "string", minLength: 1, maxLength: 48};
const boxKinds = new Set(["rectangle", "ellipse", "diamond"]);
const allowed = new Set([...boxKinds, "text", "line", "arrow"]);
const numeric = (value, limit = 10000) => Number.isFinite(value) && Math.abs(value) <= limit;
let editor, editFrame, pointerActive = false, loading = true, committedElements = "";
let view = {};

function skeleton(item) {
  const {id, type, x, y, width, height, text, points, start_id, end_id, color} = item;
  if (typeof id !== "string" || !/^[A-Za-z0-9_-]{1,48}$/.test(id) || !allowed.has(type) || !numeric(x) || !numeric(y))
    throw Error("invalid_scene_element");
  if ((width !== undefined && (!numeric(width, 4000) || width <= 0)) ||
      (height !== undefined && (!numeric(height, 4000) || height <= 0))) throw Error("invalid_scene_dimensions");
  if (text !== undefined && (typeof text !== "string" || text.length > 240)) throw Error("invalid_scene_label");
  if (type === "text" && !text?.trim()) throw Error("empty_scene_label");
  if (points && (!Array.isArray(points) || points.length < 2 || points.length > 20 ||
      points.some(point => !Array.isArray(point) || point.length !== 2 || !point.every(value => numeric(value)))))
    throw Error("invalid_scene_points");
  if (color !== undefined && !/^#[0-9a-fA-F]{6}$/.test(color)) throw Error("invalid_scene_color");
  if (type !== "arrow" && (start_id || end_id)) throw Error("invalid_scene_binding");
  const fontFamily = FONT_FAMILY.Excalifont;
  const result = {id, type, x, y, width, height, strokeColor: color, points};
  if (type === "text") Object.assign(result, {text, fontFamily});
  else if (text) result.label = {text, fontFamily};
  if (start_id) result.start = {id: start_id};
  if (end_id) result.end = {id: end_id};
  return result;
}

function centerOf(node) {
  return [node.x + (node.width ?? 100) / 2, node.y + (node.height ?? 100) / 2];
}

function edgeToward(node, center, other) {
  const [dx, dy] = [other[0] - center[0], other[1] - center[1]];
  const ax = Math.abs(dx) / ((node.width ?? 100) / 2);
  const ay = Math.abs(dy) / ((node.height ?? 100) / 2);
  const scale = node.type === "ellipse" ? Math.hypot(ax, ay) : node.type === "diamond" ? ax + ay : Math.max(ax, ay);
  return scale ? [center[0] + dx / scale, center[1] + dy / scale] : center;
}

function extend(previous, items) {
  const existing = new Map(previous.map(item => [item.id, item]));
  const added = new Map();
  for (const item of items) {
    if (existing.has(item.id) || added.has(item.id)) throw Error("scene_id_exists");
    added.set(item.id, skeleton(item));
  }
  const targets = new Map();
  for (const item of items) {
    for (const id of [item.start_id, item.end_id].filter(Boolean)) {
      const target = added.get(id) || existing.get(id);
      if (!target || target.isDeleted || !boxKinds.has(target.type)) throw Error("scene_binding_target_unavailable");
      if (existing.has(id)) {
        const {type, x, y, width, height, angle} = target;
        targets.set(id, {id, type, x, y, width, height, angle});
      }
    }
    if (item.start_id && item.end_id && !item.points) {
      const start = added.get(item.start_id) || existing.get(item.start_id);
      const end = added.get(item.end_id) || existing.get(item.end_id);
      const startCenter = centerOf(start), endCenter = centerOf(end);
      const from = edgeToward(start, startCenter, endCenter), to = edgeToward(end, endCenter, startCenter);
      Object.assign(added.get(item.id), {x: from[0], y: from[1], points: [[0, 0], [to[0] - from[0], to[1] - from[1]]]});
    }
  }
  const converted = convertToExcalidrawElements([...targets.values(), ...added.values()], {regenerateIds: false});
  for (const item of converted) {
    if (targets.has(item.id)) {
      const target = existing.get(item.id);
      const byId = new Map([...(target.boundElements || []), ...(item.boundElements || [])].map(ref => [ref.id, ref]));
      existing.set(item.id, {...target, boundElements: [...byId.values()]});
    } else {
      const { index, ...appended } = item;
      existing.set(item.id, appended);
    }
  }
  const elements = [...existing.values()];
  if (elements.length > 100 || new TextEncoder().encode(JSON.stringify(elements)).length > 112000)
    throw Error("whiteboard_scene_limit");
  return elements;
}

const sceneElements = state => state.seed?.length ? extend([], state.seed) : state.elements;
const elements = () => editor.getSceneElements().filter(item => item.type !== "image" && item.type !== "embeddable")
  .map(item => item.link ? {...item, link: null} : item);
const snapshot = () => {
  const {scrollX, scrollY, zoom} = editor.getAppState();
  return {schema_version: 1, elements: elements(), app_state: {scrollX, scrollY, zoom: {value: zoom.value}}};
};

async function settle(signal) {
  await document.fonts.ready;
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  signal?.throwIfAborted();
}

function noteEdits(scene, appState) {
  if (loading || !editor || pointerActive || appState.editingTextElement || editFrame) return;
  editFrame = requestAnimationFrame(() => {
    editFrame = undefined;
    if (pointerActive || loading) return;
    const next = JSON.stringify(elements());
    if (next !== committedElements) {
      committedElements = next;
      runtime.changed();
    }
  });
}

const initial = runtime.initialState;
view = initial.app_state;
const languages = new Set(["zh-CN", "zh-TW", "ja-JP", "fr-FR", "ru-RU", "de-DE", "es-ES", "pt-BR"]);
const locale = languages.has(runtime.appearance.locale) ? runtime.appearance.locale : "en";
let render;
const mounted = new Promise(resolve => {
  const options = {
    initialData: {elements: sceneElements(initial), appState: view, scrollToContent: !Object.hasOwn(view, "scrollX")},
    excalidrawAPI: value => { editor = value; resolve(); },
    onChange: noteEdits,
    onPointerDown: () => { if (!loading) { pointerActive = true; runtime.invalidate(); } },
    onPointerUp: () => { pointerActive = false; if (editor) noteEdits(null, editor.getAppState()); },
    onPaste: data => !data.files?.length && !data.elements?.some(item => item.type === "image"),
    UIOptions: {tools: {image: false}, canvasActions: {saveToActiveFile: false, loadScene: false, export: false}},
  };
  render = ({color_mode}) => root.render(React.createElement(Excalidraw, {...options, langCode: locale,
    theme: color_mode === "dark" ? "dark" : "light"}));
  render(runtime.appearance);
});
await mounted;
await settle();
committedElements = JSON.stringify(elements());
loading = false;

runtime.register({
  serialize: snapshot,
  appearance: render,
  async restore(state) {
    loading = true;
    view = state.app_state;
    editor.updateScene({elements: sceneElements(state), appState: view, captureUpdate: CaptureUpdateAction.NEVER});
    await settle();
    committedElements = JSON.stringify(elements());
    loading = false;
  },
  dispose() { if (editFrame) cancelAnimationFrame(editFrame); root.unmount(); },
  actions: {
    apply_scene_patch: {
      inputSchema: {type: "object", required: ["add"], properties: {add: {type: "array", minItems: 1,
        maxItems: 24, items: {type: "object", additionalProperties: true}}}},
      async run({add}, {signal}) {
        if (pointerActive || editor.getAppState().editingTextElement) throw Error("whiteboard_user_editing");
        const next = extend(elements(), add);
        signal.throwIfAborted();
        loading = true;
        try {
          editor.updateScene({elements: next, captureUpdate: CaptureUpdateAction.IMMEDIATELY});
          await settle(signal);
        } finally {
          committedElements = JSON.stringify(elements());
          loading = false;
        }
      },
    },
    focus_elements: {
      inputSchema: {type: "object", required: ["ids"], properties: {ids: {type: "array", minItems: 1,
        maxItems: 24, items: idSchema}}},
      async run({ids}, {signal}) {
        if (pointerActive || editor.getAppState().editingTextElement) throw Error("whiteboard_user_editing");
        const selection = elements().filter(item => ids.includes(item.id));
        if (selection.length !== new Set(ids).size) throw Error("scene_element_unavailable");
        signal.throwIfAborted();
        editor.scrollToContent(selection, {animate: false});
        editor.updateScene({appState: {selectedElementIds: Object.fromEntries(ids.map(id => [id, true]))},
          captureUpdate: CaptureUpdateAction.NEVER});
        await settle(signal);
      },
    },
  },
});
await runtime.ready({summary: "Excalidraw"});
