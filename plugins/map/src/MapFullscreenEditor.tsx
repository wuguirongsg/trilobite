import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "@inknote/plugin-host";
import L, { type Map as LeafletMap } from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  AMAP_ATTRIBUTION,
  AMAP_SUBDOMAINS,
  AMAP_TILE_URL,
  AMAP_RETINA_TILE_URL,
  type MapElement,
  type MapProvider,
  OSM_ATTRIBUTION,
  OSM_TILE_URL,
  calculatePolylineDistance,
  calculatePolygonArea,
  formatArea,
  formatDistance,
  getTiandituTileUrls,
  resolveProvider,
} from "./mapGeoUtils";

interface MapFullscreenEditorProps {
  open: boolean;
  onClose: () => void;
  initialCenter: [number, number];
  initialZoom: number;
  initialElements: MapElement[];
  provider: MapProvider;
  tiandituKey: string;
  onSave: (
    newElements: MapElement[],
    newCenter: [number, number],
    newZoom: number,
    newProvider: MapProvider,
  ) => void;
}

type ToolMode = "pan" | "marker" | "polyline" | "polygon" | "annotation";

const COLOR_PRESETS = [
  { label: "蓝色", value: "#2563eb" },
  { label: "绿色", value: "#16a34a" },
  { label: "橙色", value: "#d97706" },
  { label: "红色", value: "#dc2626" },
  { label: "紫色", value: "#9333ea" },
];

function getPinIcon(color: string, isSelected: boolean) {
  return L.divIcon({
    className: "inknote-fs-marker",
    html: `<span class="inknote-map-pin${isSelected ? " is-selected" : ""}" style="--pin-color:${color}" role="img" aria-label="地图标记">📍</span>`,
    iconSize: [32, 40],
    iconAnchor: [16, 38],
    // Permanent labels use this anchor, leaving the pin itself unobscured.
    tooltipAnchor: [0, -40],
  });
}

export const MapFullscreenEditor: React.FC<MapFullscreenEditorProps> = ({
  open,
  onClose,
  initialCenter,
  initialZoom,
  initialElements,
  provider,
  tiandituKey,
  onSave,
}) => {
  const [activeTool, setActiveTool] = useState<ToolMode>("pan");
  const [elements, setElements] = useState<MapElement[]>(initialElements);
  const [draftCoords, setDraftCoords] = useState<[number, number][]>([]);
  const [selectedElementId, setSelectedElementId] = useState<string | null>(null);
  const [currentProvider, setCurrentProvider] = useState<MapProvider>(provider);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<LeafletMap | null>(null);
  const layerGroupRef = useRef<L.LayerGroup | null>(null);
  const draftLayerRef = useRef<L.LayerGroup | null>(null);

  // Sync initial state when modal opens
  useEffect(() => {
    if (open) {
      setElements(initialElements);
      setDraftCoords([]);
      setSelectedElementId(null);
      setCurrentProvider(provider);
      setActiveTool("pan");
    }
  }, [open, initialElements, provider]);

  const activeProviderKey = resolveProvider(currentProvider, tiandituKey);

  // Re-render elements layer on Leaflet map
  const renderElementsOnMap = useCallback(
    (_map: LeafletMap, items: MapElement[], selectedId: string | null) => {
      if (!layerGroupRef.current) return;
      layerGroupRef.current.clearLayers();

      items.forEach((elem) => {
        const isSelected = elem.id === selectedId;
        const color = elem.meta?.color || (isSelected ? "#ef4444" : "#2563eb");
        const titleText = elem.meta?.title || "";
        const descText = elem.meta?.description || "";

        if (elem.type === "marker") {
          const pos = elem.coordinates as [number, number];
          const markerIcon = getPinIcon(color, isSelected);
          const m = L.marker(pos, { icon: markerIcon });
          if (titleText || descText) {
            const labelHtml = `<div style="font-size:13px;line-height:1.4;"><strong>${titleText || "标记点"}</strong>${descText ? `<br/><span style="opacity:0.85;font-size:12px;">${descText}</span>` : ""}</div>`;
            m.bindTooltip(labelHtml, { permanent: true, direction: "top" });
          }
          m.on("click", (e) => {
            L.DomEvent.stopPropagation(e);
            setSelectedElementId(elem.id);
          });
          m.addTo(layerGroupRef.current!);
        } else if (elem.type === "polyline") {
          const coords = elem.coordinates as [number, number][];
          const dist = elem.meta?.distance ?? calculatePolylineDistance(coords);
          L.polyline(coords, {
            color,
            weight: isSelected ? 16 : 13,
            opacity: isSelected ? 0.38 : 0.26,
            interactive: false,
          }).addTo(layerGroupRef.current!);
          const line = L.polyline(coords, {
            color,
            weight: isSelected ? 7 : 5,
            dashArray: isSelected ? "6, 6" : undefined,
            className: "inknote-map-glow-line",
          });
          const labelHtml = `<div style="font-size:13px;line-height:1.4;"><strong>${titleText || "线路"}</strong>: ${formatDistance(dist)}${descText ? `<br/><span style="opacity:0.85;font-size:12px;">${descText}</span>` : ""}</div>`;
          line.bindTooltip(labelHtml, { permanent: true, direction: "center" });
          line.on("click", (e) => {
            L.DomEvent.stopPropagation(e);
            setSelectedElementId(elem.id);
          });
          line.addTo(layerGroupRef.current!);
          coords.forEach((coord) => {
            L.circleMarker(coord, {
              radius: isSelected ? 6 : 5,
              color: "#ffffff",
              weight: 2.5,
              fillColor: color,
              fillOpacity: 1,
              className: "inknote-map-route-node",
            })
              .on("click", (e) => {
                L.DomEvent.stopPropagation(e);
                setSelectedElementId(elem.id);
              })
              .addTo(layerGroupRef.current!);
          });
        } else if (elem.type === "polygon") {
          const coords = elem.coordinates as [number, number][];
          const area = elem.meta?.area ?? calculatePolygonArea(coords);
          L.polygon(coords, {
            color,
            fillColor: color,
            fillOpacity: 0,
            weight: isSelected ? 14 : 12,
            opacity: isSelected ? 0.42 : 0.3,
            interactive: false,
          }).addTo(layerGroupRef.current!);
          const poly = L.polygon(coords, {
            color,
            fillColor: color,
            fillOpacity: isSelected ? 0.4 : 0.25,
            weight: isSelected ? 5 : 4,
            className: "inknote-map-glow-polygon",
          });
          const labelHtml = `<div style="font-size:13px;line-height:1.4;"><strong>${titleText || "圈地"}</strong>: ${formatArea(area)}${descText ? `<br/><span style="opacity:0.85;font-size:12px;">${descText}</span>` : ""}</div>`;
          poly.bindTooltip(labelHtml, { permanent: true, direction: "center" });
          poly.on("click", (e) => {
            L.DomEvent.stopPropagation(e);
            setSelectedElementId(elem.id);
          });
          poly.addTo(layerGroupRef.current!);
        } else if (elem.type === "annotation") {
          const pos = elem.coordinates as [number, number];
          const text = titleText || "批注笔记";
          const descHtml = descText
            ? `<div style="margin-top:4px;font-weight:normal;font-size:12px;line-height:1.45;color:#713f12;white-space:normal;">${descText}</div>`
            : "";
          const annotationMarker = L.marker(pos, {
            icon: L.divIcon({
              className: "inknote-annotation-badge",
              html: `<div style="width:180px;background:#fef08a;color:#854d0e;border:1px solid #ca8a04;border-radius:3px;padding:10px 12px;font-size:13px;font-weight:600;box-shadow:2px 3px 8px rgba(120,83,12,0.28);line-height:1.35;transform:rotate(-1deg);${
                isSelected ? "outline:2px solid #ef4444;" : ""
              }"><div style="display:flex;gap:5px;align-items:flex-start;"><span aria-hidden=\"true\">📌</span><span style="overflow-wrap:anywhere;">${text}</span></div>${descHtml}</div>`,
              iconAnchor: [0, 0],
            }),
          });
          annotationMarker.on("click", (e) => {
            L.DomEvent.stopPropagation(e);
            setSelectedElementId(elem.id);
          });
          annotationMarker.addTo(layerGroupRef.current!);
        }
      });
    },
    [],
  );

  // Re-render draft drawing layer
  const renderDraftOnMap = useCallback((coords: [number, number][], mode: ToolMode) => {
    if (!draftLayerRef.current) return;
    draftLayerRef.current.clearLayers();
    if (coords.length === 0) return;

    if (mode === "polyline") {
      coords.forEach((c) => {
        L.circleMarker(c, { radius: 5, color: "#16a34a", fillColor: "#22c55e", fillOpacity: 1 }).addTo(
          draftLayerRef.current!,
        );
      });
      if (coords.length > 1) {
        const dist = calculatePolylineDistance(coords);
        const line = L.polyline(coords, { color: "#16a34a", weight: 4, dashArray: "5,5" });
        line.bindTooltip(`绘制中线路: ${formatDistance(dist)}`, { permanent: true, direction: "top" });
        line.addTo(draftLayerRef.current!);
      }
    } else if (mode === "polygon") {
      coords.forEach((c) => {
        L.circleMarker(c, { radius: 5, color: "#d97706", fillColor: "#f59e0b", fillOpacity: 1 }).addTo(
          draftLayerRef.current!,
        );
      });
      if (coords.length > 1) {
        L.polyline(coords, { color: "#d97706", weight: 3, dashArray: "5,5" }).addTo(draftLayerRef.current!);
      }
      if (coords.length >= 3) {
        const area = calculatePolygonArea(coords);
        const poly = L.polygon(coords, { color: "#d97706", fillColor: "#f59e0b", fillOpacity: 0.3 });
        poly.bindTooltip(`绘制中地块: ${formatArea(area)}`, { permanent: true, direction: "center" });
        poly.addTo(draftLayerRef.current!);
      }
    }
  }, []);

  // 1. Initialize Leaflet Map instance & setup ResizeObserver for full-screen layout
  useEffect(() => {
    if (!open || !containerRef.current || !L) return;

    if (!mapRef.current) {
      const map = L.map(containerRef.current, {
        center: initialCenter,
        zoom: initialZoom,
        zoomControl: false,
        attributionControl: true,
      });

      L.control.zoom({ position: "bottomright" }).addTo(map);

      const layerGroup = L.layerGroup().addTo(map);
      const draftLayer = L.layerGroup().addTo(map);
      layerGroupRef.current = layerGroup;
      draftLayerRef.current = draftLayer;

      mapRef.current = map;
    }

    const map = mapRef.current;

    // Trigger size invalidation on rAF + timer to guarantee full-screen expansion
    const timer = window.setTimeout(() => {
      map.invalidateSize();
    }, 50);

    const raf = window.requestAnimationFrame(() => {
      map.invalidateSize();
    });

    // ResizeObserver to handle container size changes
    const resizeObserver = new ResizeObserver(() => {
      map.invalidateSize();
    });
    resizeObserver.observe(containerRef.current);

    return () => {
      window.clearTimeout(timer);
      window.cancelAnimationFrame(raf);
      resizeObserver.disconnect();
      if (mapRef.current) {
        mapRef.current.remove();
        mapRef.current = null;
        layerGroupRef.current = null;
        draftLayerRef.current = null;
      }
    };
  }, [open, initialCenter, initialZoom]);

  // 2. Setup / Update Tile Layer
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !open) return;

    map.eachLayer((l) => {
      if (l instanceof L.TileLayer) {
        map.removeLayer(l);
      }
    });

    const isRetina = typeof window !== "undefined" && window.devicePixelRatio > 1;

    // 与内嵌 MapBlock 一致：不用 detectRetina。
    // Leaflet detectRetina 会请求 zoom+1 瓦片再缩小显示，导致地名/路名字号偏小。
    // 高清屏仅对高德使用 scale=2 视网膜瓦片（同 zoom，文字大小正常、更清晰）。
    if (activeProviderKey === "tianditu" && tiandituKey) {
      const urls = getTiandituTileUrls(tiandituKey);
      L.tileLayer(urls.base, {
        subdomains: urls.subdomains,
        attribution: urls.attribution,
        maxZoom: 18,
      }).addTo(map);
      L.tileLayer(urls.annotation, {
        subdomains: urls.subdomains,
        maxZoom: 18,
      }).addTo(map);
    } else if (activeProviderKey === "amap" || (activeProviderKey === "tianditu" && !tiandituKey)) {
      const amapUrl = isRetina ? AMAP_RETINA_TILE_URL : AMAP_TILE_URL;
      L.tileLayer(amapUrl, {
        subdomains: AMAP_SUBDOMAINS,
        attribution: AMAP_ATTRIBUTION,
        maxZoom: 18,
      }).addTo(map);
    } else {
      L.tileLayer(OSM_TILE_URL, {
        attribution: OSM_ATTRIBUTION,
        maxZoom: 19,
      }).addTo(map);
    }
  }, [open, activeProviderKey, tiandituKey]);

  // 3. Update map element renderings when elements/selection changes
  useEffect(() => {
    if (mapRef.current && open) {
      renderElementsOnMap(mapRef.current, elements, selectedElementId);
    }
  }, [open, elements, selectedElementId, renderElementsOnMap]);

  // Update draft drawing layer
  useEffect(() => {
    renderDraftOnMap(draftCoords, activeTool);
  }, [draftCoords, activeTool, renderDraftOnMap]);

  // Map Click Listener for interactive tool drawing (In-App Direct Creation)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !open) return;

    const handleMapClick = (e: L.LeafletMouseEvent) => {
      const lat = Number(e.latlng.lat.toFixed(6));
      const lng = Number(e.latlng.lng.toFixed(6));

      if (activeTool === "marker") {
        const count = elements.filter((el) => el.type === "marker").length + 1;
        const newElem: MapElement = {
          id: `marker-${Date.now()}`,
          type: "marker",
          coordinates: [lat, lng],
          meta: { title: `标记点 ${count}`, color: "#2563eb" },
        };
        setElements((prev) => [...prev, newElem]);
        setSelectedElementId(newElem.id);
        setActiveTool("pan");
      } else if (activeTool === "annotation") {
        const count = elements.filter((el) => el.type === "annotation").length + 1;
        const newElem: MapElement = {
          id: `annotation-${Date.now()}`,
          type: "annotation",
          coordinates: [lat, lng],
          meta: { title: `地图批注 ${count}` },
        };
        setElements((prev) => [...prev, newElem]);
        setSelectedElementId(newElem.id);
        setActiveTool("pan");
      } else if (activeTool === "polyline" || activeTool === "polygon") {
        setDraftCoords((prev) => [...prev, [lat, lng]]);
      } else if (activeTool === "pan") {
        setSelectedElementId(null);
      }
    };

    map.on("click", handleMapClick);
    return () => {
      map.off("click", handleMapClick);
    };
  }, [open, activeTool, elements]);

  const finishDrafting = () => {
    if (activeTool === "polyline" && draftCoords.length >= 2) {
      const dist = calculatePolylineDistance(draftCoords);
      const count = elements.filter((el) => el.type === "polyline").length + 1;
      const newElem: MapElement = {
        id: `polyline-${Date.now()}`,
        type: "polyline",
        coordinates: draftCoords,
        meta: { title: `规划线路 ${count}`, distance: dist, color: "#16a34a" },
      };
      setElements((prev) => [...prev, newElem]);
      setSelectedElementId(newElem.id);
    } else if (activeTool === "polygon" && draftCoords.length >= 3) {
      const area = calculatePolygonArea(draftCoords);
      const count = elements.filter((el) => el.type === "polygon").length + 1;
      const newElem: MapElement = {
        id: `polygon-${Date.now()}`,
        type: "polygon",
        coordinates: draftCoords,
        meta: { title: `圈选地块 ${count}`, area, color: "#d97706" },
      };
      setElements((prev) => [...prev, newElem]);
      setSelectedElementId(newElem.id);
    }
    setDraftCoords([]);
    setActiveTool("pan");
  };

  const popDraftCoord = () => {
    setDraftCoords((prev) => prev.slice(0, -1));
  };

  const cancelDrafting = () => {
    setDraftCoords([]);
    setActiveTool("pan");
  };

  const handleDeleteSelected = () => {
    if (!selectedElementId) return;
    setElements((prev) => prev.filter((el) => el.id !== selectedElementId));
    setSelectedElementId(null);
  };

  const updateSelectedMeta = (patch: Partial<MapElement["meta"]>) => {
    if (!selectedElementId) return;
    setElements((prev) =>
      prev.map((el) => {
        if (el.id !== selectedElementId) return el;
        return {
          ...el,
          meta: { ...el.meta, ...patch },
        };
      }),
    );
  };

  const handleSaveAndClose = () => {
    const map = mapRef.current;
    let center: [number, number] = initialCenter;
    let zoom = initialZoom;

    if (map) {
      const c = map.getCenter();
      center = [Number(c.lat.toFixed(6)), Number(c.lng.toFixed(6))];
      zoom = map.getZoom();
    }

    onSave(elements, center, zoom, currentProvider);
    onClose();
  };

  if (!open) return null;

  const selectedElement = elements.find((el) => el.id === selectedElementId);

  // Calculate aggregate stats
  const totalDistance = elements
    .filter((e) => e.type === "polyline")
    .reduce((sum, e) => sum + (e.meta?.distance ?? calculatePolylineDistance(e.coordinates as [number, number][])), 0);

  const totalArea = elements
    .filter((e) => e.type === "polygon")
    .reduce((sum, e) => sum + (e.meta?.area ?? calculatePolygonArea(e.coordinates as [number, number][])), 0);

  return createPortal(
    <div
      className="inknote-map-fullscreen-container fixed inset-0 z-[9999] flex flex-col bg-surface text-on-surface"
      role="dialog"
      aria-modal="true"
      aria-label="地图全屏沉浸编辑"
    >
      <style>{`
        .inknote-map-fullscreen-container .leaflet-container {
          width: 100% !important;
          height: 100% !important;
          background: #f8fafc !important;
        }
        .inknote-map-fullscreen-container .inknote-fs-marker {
          border: 0;
          background: transparent;
        }
        .inknote-map-fullscreen-container .inknote-map-pin {
          display: block;
          font-size: 32px;
          line-height: 40px;
          filter: drop-shadow(0 3px 3px rgba(15, 23, 42, .38)) drop-shadow(0 0 7px var(--pin-color, #2563eb));
          transform-origin: 50% 100%;
        }
        .inknote-map-fullscreen-container .inknote-map-pin.is-selected { transform: scale(1.16); }
        .inknote-map-fullscreen-container .inknote-map-glow-line,
        .inknote-map-fullscreen-container .inknote-map-glow-polygon {
          filter: drop-shadow(0 0 3px currentColor) drop-shadow(0 0 8px currentColor);
        }
        .inknote-map-fullscreen-container .inknote-map-route-node {
          filter: drop-shadow(0 0 5px currentColor);
        }
      `}</style>

      {/* Top Controls Toolbar */}
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-outline-variant/30 bg-surface-container/90 px-4 backdrop-blur-md z-10 shadow-sm">
        {/* Tool modes */}
        <div className="flex items-center gap-1 rounded-lg border border-outline-variant/30 bg-surface-container-low p-1">
          <button
            type="button"
            onClick={() => {
              cancelDrafting();
              setActiveTool("pan");
            }}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all ${
              activeTool === "pan"
                ? "bg-primary text-on-primary shadow-sm"
                : "text-on-surface-variant hover:bg-surface-container-high"
            }`}
          >
            ✋ 浏览平移
          </button>
          <button
            type="button"
            onClick={() => {
              cancelDrafting();
              setActiveTool("marker");
            }}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all ${
              activeTool === "marker"
                ? "bg-primary text-on-primary shadow-sm"
                : "text-on-surface-variant hover:bg-surface-container-high"
            }`}
          >
            📍 打点标记
          </button>
          <button
            type="button"
            onClick={() => {
              setDraftCoords([]);
              setActiveTool("polyline");
            }}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all ${
              activeTool === "polyline"
                ? "bg-primary text-on-primary shadow-sm"
                : "text-on-surface-variant hover:bg-surface-container-high"
            }`}
          >
            🛣️ 线路规划
          </button>
          <button
            type="button"
            onClick={() => {
              setDraftCoords([]);
              setActiveTool("polygon");
            }}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all ${
              activeTool === "polygon"
                ? "bg-primary text-on-primary shadow-sm"
                : "text-on-surface-variant hover:bg-surface-container-high"
            }`}
          >
            📐 圈地划界
          </button>
          <button
            type="button"
            onClick={() => {
              cancelDrafting();
              setActiveTool("annotation");
            }}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all ${
              activeTool === "annotation"
                ? "bg-primary text-on-primary shadow-sm"
                : "text-on-surface-variant hover:bg-surface-container-high"
            }`}
          >
            💬 地图批注
          </button>
        </div>

        {/* Center Stats Bar */}
        <div className="hidden md:flex items-center gap-3 font-mono text-xs text-on-surface-variant/70 bg-surface-container-high/40 px-3 py-1 rounded-full border border-outline-variant/20">
          <span>要素总数: {elements.length}</span>
          {totalDistance > 0 && <span>| 线路里程: {formatDistance(totalDistance)}</span>}
          {totalArea > 0 && <span>| 圈地面积: {formatArea(totalArea)}</span>}
        </div>

        {/* Right actions */}
        <div className="flex items-center gap-2">
          <select
            value={currentProvider}
            onChange={(e) => setCurrentProvider(e.target.value as MapProvider)}
            className="rounded-md border border-outline-variant/40 bg-surface-container-low px-2 py-1.5 text-xs text-on-surface focus:outline-none"
          >
            <option value="auto">🌐 自动 (当前: {activeProviderKey})</option>
            <option value="amap">🇨🇳 高德地图 (免 Key)</option>
            <option value="tianditu">🇨🇳 天地图 (需 Key)</option>
            <option value="osm">🗺️ OpenStreetMap</option>
          </select>

          <button
            type="button"
            onClick={handleSaveAndClose}
            className="rounded-md bg-primary px-4 py-1.5 text-xs font-medium text-on-primary shadow hover:bg-primary/90"
          >
            ✓ 完成编辑并返回笔记
          </button>
        </div>
      </div>

      {/* Active Drafting Control Bar */}
      {(activeTool === "polyline" || activeTool === "polygon") && (
        <div className="flex items-center justify-between border-b border-amber-500/30 bg-amber-500/10 px-4 py-2 text-xs text-amber-700 dark:text-amber-300 z-10">
          <div>
            <span>
              {activeTool === "polyline"
                ? "🛣️ 【线路规划】：请在地图上依次点击各节点。"
                : "📐 【圈地划界】：请在地图上依次点击多边形各顶点。"}
              （已添加 <strong>{draftCoords.length}</strong> 个点）
            </span>
          </div>
          <div className="flex gap-2">
            {draftCoords.length > 0 && (
              <button
                type="button"
                onClick={popDraftCoord}
                className="rounded border border-amber-500/40 px-2 py-1 text-xs hover:bg-amber-500/20"
              >
                ↩️ 撤销上一点
              </button>
            )}
            <button
              type="button"
              onClick={finishDrafting}
              disabled={
                (activeTool === "polyline" && draftCoords.length < 2) ||
                (activeTool === "polygon" && draftCoords.length < 3)
              }
              className="rounded bg-amber-600 px-3 py-1 text-xs font-semibold text-white shadow disabled:opacity-40 hover:bg-amber-700"
            >
              ✓ 完成当前{activeTool === "polyline" ? "线路" : "圈地"}
            </button>
            <button
              type="button"
              onClick={cancelDrafting}
              className="rounded border border-amber-500/40 px-2 py-1 text-xs hover:bg-amber-500/20"
            >
              取消
            </button>
          </div>
        </div>
      )}

      {/* Fullscreen Map Canvas Container */}
      <div className="relative w-full flex-1 min-h-0 min-w-0 overflow-hidden">
        <div ref={containerRef} className="absolute inset-0 w-full h-full" />

        {/* Selected Element Inspector Panel (Bottom Left Overlay) */}
        {selectedElement && (
          <div className="absolute bottom-6 left-6 z-[400] w-80 rounded-xl border border-outline-variant/40 bg-surface/95 p-4 shadow-2xl backdrop-blur-md text-on-surface">
            <div className="flex items-center justify-between border-b border-outline-variant/20 pb-2 mb-3">
              <span className="text-xs font-semibold text-primary">
                {selectedElement.type === "marker" && "📍 标记点属性"}
                {selectedElement.type === "polyline" && "🛣️ 线路规划属性"}
                {selectedElement.type === "polygon" && "📐 圈地块属性"}
                {selectedElement.type === "annotation" && "💬 地图批注属性"}
              </span>
              <button
                type="button"
                onClick={() => setSelectedElementId(null)}
                className="text-xs text-on-surface-variant/60 hover:text-on-surface"
              >
                ✕
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <label className="block text-[11px] font-medium text-on-surface-variant mb-1">
                  名称 / 标题
                </label>
                <input
                  type="text"
                  value={selectedElement.meta?.title || ""}
                  onChange={(e) => updateSelectedMeta({ title: e.target.value })}
                  placeholder="输入名称..."
                  className="w-full rounded border border-outline-variant/40 bg-surface-container-low px-2 py-1.5 text-xs text-on-surface focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-[11px] font-medium text-on-surface-variant mb-1">
                  详细说明 / 备注
                </label>
                <input
                  type="text"
                  value={selectedElement.meta?.description || ""}
                  onChange={(e) => updateSelectedMeta({ description: e.target.value })}
                  placeholder="输入备注..."
                  className="w-full rounded border border-outline-variant/40 bg-surface-container-low px-2 py-1.5 text-xs text-on-surface focus:outline-none"
                />
              </div>

              {selectedElement.type !== "annotation" && (
                <div>
                  <label className="block text-[11px] font-medium text-on-surface-variant mb-1">
                    主题颜色
                  </label>
                  <div className="flex gap-1.5">
                    {COLOR_PRESETS.map((c) => (
                      <button
                        key={c.value}
                        type="button"
                        onClick={() => updateSelectedMeta({ color: c.value })}
                        className={`h-6 w-6 rounded-full border-2 border-white shadow transition-transform ${
                          (selectedElement.meta?.color || "#2563eb") === c.value
                            ? "scale-125 ring-2 ring-primary"
                            : "opacity-80 hover:scale-110"
                        }`}
                        style={{ backgroundColor: c.value }}
                        title={c.label}
                      />
                    ))}
                  </div>
                </div>
              )}

              {/* Quantified Metrics */}
              {selectedElement.type === "polyline" && (
                <div className="rounded bg-surface-container-high/60 p-2 font-mono text-[11px]">
                  线路总长度:{" "}
                  <strong>
                    {formatDistance(
                      selectedElement.meta?.distance ??
                        calculatePolylineDistance(selectedElement.coordinates as [number, number][]),
                    )}
                  </strong>
                </div>
              )}

              {selectedElement.type === "polygon" && (
                <div className="rounded bg-surface-container-high/60 p-2 font-mono text-[11px]">
                  圈地总面积:{" "}
                  <strong>
                    {formatArea(
                      selectedElement.meta?.area ??
                        calculatePolygonArea(selectedElement.coordinates as [number, number][]),
                    )}
                  </strong>
                </div>
              )}

              <div className="pt-2 border-t border-outline-variant/20 flex justify-end">
                <button
                  type="button"
                  onClick={handleDeleteSelected}
                  className="rounded bg-error/10 border border-error/20 px-3 py-1 text-xs font-medium text-error hover:bg-error/20"
                >
                  🗑️ 删除此要素
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
};
