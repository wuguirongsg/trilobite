import type { InkStaticBlockPlugin } from "@inknote/plugin-sdk";
import { MapBlock } from "./MapBlock";
import {
  type MapElement,
  calculatePolylineDistance,
  calculatePolygonArea,
  formatArea,
  formatDistance,
} from "./mapGeoUtils";

/* eslint-disable @typescript-eslint/no-explicit-any */

const BLOCK_TYPE = "map";
const PLACEHOLDER = "<!-- map (interactive content in blocknote_content) -->";

function safeParseElements(jsonStr: unknown): MapElement[] {
  if (typeof jsonStr !== "string" || !jsonStr.trim()) return [];
  try {
    const parsed = JSON.parse(jsonStr);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

const mapPlugin: InkStaticBlockPlugin = {
  manifest: {
    id: "inknote.map",
    blockType: BLOCK_TYPE,
    name: "Map",
    version: "0.2.0",
    apiVersion: "0.1",
    kind: "static-block",
    main: "index.js",
    source: "bundled",
    defaultEnabled: true,
    description:
      "Interactive Leaflet map block supporting OSM & Tianditu tiles, route planning, polygon land enclosure, and full-screen annotations.",
  },
  blockSpec: MapBlock,
  slashItems: ({ editor, tr }) => [
    {
      title: "地图",
      onItemClick: () => {
        const block = editor.getTextCursorPosition().block;
        editor.replaceBlocks([block], [{ type: BLOCK_TYPE, props: {} }]);
      },
      aliases: ["map", "leaflet", "osm", "tianditu", "天地图", "地图", "位置", "路线", "规划"],
      group: tr("slash_menu.group_media"),
      icon: <span className="text-base">⌖</span>,
      hint: "插入在线地图（支持线路规划、圈地划界与全屏编辑）",
    },
  ],
  codeFence: ({ lang }) => {
    if (lang !== BLOCK_TYPE) return null;
    return { type: BLOCK_TYPE, props: {} };
  },
  serializeMarkdown: (block) => (block?.type === BLOCK_TYPE ? PLACEHOLDER : null),
  renderSnapshotHtml: async (block) => {
    const lat = Number(block.props?.markerLat ?? block.props?.lat ?? 0);
    const lng = Number(block.props?.markerLng ?? block.props?.lng ?? 0);
    const zoom = Number(block.props?.zoom ?? 10);
    const elements = safeParseElements(block.props?.elements);

    const routes = elements.filter((e) => e.type === "polyline");
    const polygons = elements.filter((e) => e.type === "polygon");
    const annotations = elements.filter((e) => e.type === "annotation" || e.type === "marker");

    const totalDist = routes.reduce(
      (sum, e) => sum + (e.meta?.distance ?? calculatePolylineDistance(e.coordinates as [number, number][])),
      0,
    );
    const totalArea = polygons.reduce(
      (sum, e) => sum + (e.meta?.area ?? calculatePolygonArea(e.coordinates as [number, number][])),
      0,
    );

    const summaryParts: string[] = [];
    if (routes.length > 0) summaryParts.push(`线路 ${routes.length} 条 (${formatDistance(totalDist)})`);
    if (polygons.length > 0) summaryParts.push(`圈地 ${polygons.length} 块 (${formatArea(totalArea)})`);
    if (annotations.length > 0) summaryParts.push(`标记/批注 ${annotations.length} 项`);

    const label = `${lat.toFixed(5)}, ${lng.toFixed(5)} · z${zoom}`;
    const summaryText = summaryParts.length > 0 ? `<br><strong>规划摘要:</strong> ${summaryParts.join(" · ")}` : "";

    return `<div class="map-snapshot" style="border:1px solid #cbd5e1;border-radius:8px;padding:16px;background:#f8fafc;color:#334155;font-size:13px;">Map location: ${label}${summaryText}<br><span style="color:#64748b;font-size:11px;">© OpenStreetMap / 天地图 Tianditu</span></div>`;
  },
  toSearchText: (block) => {
    const lat = block.props?.markerLat ?? block.props?.lat ?? "";
    const lng = block.props?.markerLng ?? block.props?.lng ?? "";
    const elements = safeParseElements(block.props?.elements);
    const elementTitles = elements.map((e) => e.meta?.title || "").join(" ");
    return `map ${lat} ${lng} ${elementTitles}`.trim();
  },
};

export default mapPlugin;
