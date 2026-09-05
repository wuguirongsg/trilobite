import { createReactBlockSpec } from "@blocknote/react";
import L, { type LatLngExpression, type Map as LeafletMap, type Marker } from "leaflet";
import "leaflet/dist/leaflet.css";
import { useCallback, useEffect, useRef, useState } from "react";
import { ResizeHandle, withBlockError } from "@inknote/plugin-host";
import { MapFullscreenEditor } from "./MapFullscreenEditor";
import { MapSettingsModal } from "./MapSettingsModal";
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

const BLOCK_TYPE = "map";
const DEFAULT_LAT = 39.9042;
const DEFAULT_LNG = 116.4074;
const DEFAULT_ZOOM = 10;
const DEFAULT_HEIGHT = 420;
const MIN_WIDTH = 320;
const MIN_HEIGHT = 240;
const MAX_HEIGHT = 720;

function finiteNumber(value: unknown, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

function formatCoord(value: number): string {
  return value.toFixed(5);
}

function clamp(value: number, min: number, max: number): number {
  return Math.round(Math.max(min, Math.min(value, max)));
}

function safeParseElements(jsonStr: unknown): MapElement[] {
  if (typeof jsonStr !== "string" || !jsonStr.trim()) return [];
  try {
    const parsed = JSON.parse(jsonStr);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function getMarkerIcon() {
  if (!L) return undefined;
  return L.divIcon({
    className: "inknote-map-marker",
    html: '<span class="inknote-map-pin" role="img" aria-label="地图位置">📍</span>',
    iconSize: [32, 40],
    iconAnchor: [16, 38],
    // Keep permanent labels above the full pin instead of covering it.
    tooltipAnchor: [0, -40],
  });
}

function getPinIcon(color: string, isSelected = false) {
  return L.divIcon({
    className: "inknote-map-marker",
    html: `<span class="inknote-map-pin${isSelected ? " is-selected" : ""}" style="--pin-color:${color}" role="img" aria-label="地图标记">📍</span>`,
    iconSize: [32, 40],
    iconAnchor: [16, 38],
    tooltipAnchor: [0, -40],
  });
}

export const MapBlock = createReactBlockSpec(
  {
    type: BLOCK_TYPE,
    propSchema: {
      lat: { default: DEFAULT_LAT },
      lng: { default: DEFAULT_LNG },
      zoom: { default: DEFAULT_ZOOM },
      markerLat: { default: DEFAULT_LAT },
      markerLng: { default: DEFAULT_LNG },
      title: { default: "" },
      width: { default: 0 },
      height: { default: DEFAULT_HEIGHT },
      provider: { default: "auto" as MapProvider },
      tiandituKey: { default: "" },
      elements: { default: "[]" },
    },
    content: "none",
  },
  {
    render: withBlockError(({ block, editor }) => {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const editable = (editor as any).isEditable !== false;
      const wrapperRef = useRef<HTMLDivElement | null>(null);
      const containerRef = useRef<HTMLDivElement | null>(null);
      const mapRef = useRef<LeafletMap | null>(null);
      const markerRef = useRef<Marker | null>(null);
      const layerGroupRef = useRef<L.LayerGroup | null>(null);

      const blockRef = useRef(block);
      const latestPropsRef = useRef(block.props);
      const initialCenterRef = useRef<LatLngExpression | null>(null);
      const initialMarkerRef = useRef<LatLngExpression | null>(null);
      const initialZoomRef = useRef<number | null>(null);

      const [showSettings, setShowSettings] = useState(false);
      const [showFullscreen, setShowFullscreen] = useState(false);

      const providerSetting = (block.props.provider || "auto") as MapProvider;
      const tiandituKey = (block.props.tiandituKey || "").trim();
      const elements = safeParseElements(block.props.elements);
      const resolvedProviderKey = resolveProvider(providerSetting, tiandituKey);

      const center: LatLngExpression = [
        finiteNumber(block.props.lat, DEFAULT_LAT),
        finiteNumber(block.props.lng, DEFAULT_LNG),
      ];
      const markerPosition: LatLngExpression = [
        finiteNumber(block.props.markerLat, finiteNumber(block.props.lat, DEFAULT_LAT)),
        finiteNumber(block.props.markerLng, finiteNumber(block.props.lng, DEFAULT_LNG)),
      ];
      const zoom = finiteNumber(block.props.zoom, DEFAULT_ZOOM);
      const storedWidth = finiteNumber(block.props.width, 0);
      const storedHeight = finiteNumber(block.props.height, DEFAULT_HEIGHT);

      const [draftSize, setDraftSize] = useState({
        width: storedWidth,
        height: storedHeight,
      });

      useEffect(() => {
        setDraftSize({ width: storedWidth, height: storedHeight });
      }, [storedWidth, storedHeight]);

      useEffect(() => {
        blockRef.current = block;
        latestPropsRef.current = block.props;
      }, [block]);

      if (!initialCenterRef.current) initialCenterRef.current = center;
      if (!initialMarkerRef.current) initialMarkerRef.current = markerPosition;
      if (initialZoomRef.current === null) initialZoomRef.current = zoom;

      const persistMapState = useCallback(
        (map: LeafletMap, marker?: Marker | null) => {
          const nextCenter = map.getCenter();
          const markerCenter = marker?.getLatLng() ?? nextCenter;
          const current = latestPropsRef.current;
          const nextProps = {
            lat: Number(nextCenter.lat.toFixed(6)),
            lng: Number(nextCenter.lng.toFixed(6)),
            zoom: map.getZoom(),
            markerLat: Number(markerCenter.lat.toFixed(6)),
            markerLng: Number(markerCenter.lng.toFixed(6)),
          };

          if (
            current.lat === nextProps.lat &&
            current.lng === nextProps.lng &&
            current.zoom === nextProps.zoom &&
            current.markerLat === nextProps.markerLat &&
            current.markerLng === nextProps.markerLng
          ) {
            return;
          }

          latestPropsRef.current = { ...current, ...nextProps };
          editor.updateBlock(blockRef.current, { props: nextProps });
        },
        [editor],
      );

      const renderElementsOnInlineMap = useCallback((items: MapElement[]) => {
        if (!layerGroupRef.current) return;
        layerGroupRef.current.clearLayers();

        items.forEach((elem) => {
          const color = elem.meta?.color || "#2563eb";
          const title = elem.meta?.title || "";
          const desc = elem.meta?.description || "";

          if (elem.type === "marker") {
            const pos = elem.coordinates as [number, number];
            const m = L.marker(pos, {
              icon: getPinIcon(color),
            });
            if (title || desc) {
              const labelHtml = `<div style="font-size:13px;line-height:1.4;"><strong>${title || "标记点"}</strong>${desc ? `<br/><span style="opacity:0.85;font-size:12px;">${desc}</span>` : ""}</div>`;
              m.bindTooltip(labelHtml, { permanent: true, direction: "top" });
            }
            m.addTo(layerGroupRef.current!);
          } else if (elem.type === "polyline") {
            const coords = elem.coordinates as [number, number][];
            const dist = elem.meta?.distance ?? calculatePolylineDistance(coords);
            L.polyline(coords, { color, weight: 13, opacity: 0.26, interactive: false }).addTo(layerGroupRef.current!);
            const line = L.polyline(coords, { color, weight: 5, className: "inknote-map-glow-line" });
            const labelHtml = `<div style="font-size:13px;line-height:1.4;"><strong>${title || "线路"}</strong>: ${formatDistance(dist)}${desc ? `<br/><span style="opacity:0.85;font-size:12px;">${desc}</span>` : ""}</div>`;
            line.bindTooltip(labelHtml, { permanent: true, direction: "center" });
            line.addTo(layerGroupRef.current!);
            coords.forEach((coord) => {
              L.circleMarker(coord, {
                radius: 5,
                color: "#ffffff",
                weight: 2.5,
                fillColor: color,
                fillOpacity: 1,
                className: "inknote-map-route-node",
              }).addTo(layerGroupRef.current!);
            });
          } else if (elem.type === "polygon") {
            const coords = elem.coordinates as [number, number][];
            const area = elem.meta?.area ?? calculatePolygonArea(coords);
            L.polygon(coords, {
              color,
              fillColor: color,
              fillOpacity: 0,
              weight: 12,
              opacity: 0.3,
              interactive: false,
            }).addTo(layerGroupRef.current!);
            const poly = L.polygon(coords, {
              color,
              fillColor: color,
              fillOpacity: 0.24,
              weight: 4,
              className: "inknote-map-glow-polygon",
            });
            const labelHtml = `<div style="font-size:13px;line-height:1.4;"><strong>${title || "圈地"}</strong>: ${formatArea(area)}${desc ? `<br/><span style="opacity:0.85;font-size:12px;">${desc}</span>` : ""}</div>`;
            poly.bindTooltip(labelHtml, { permanent: true, direction: "center" });
            poly.addTo(layerGroupRef.current!);
          } else if (elem.type === "annotation") {
            const pos = elem.coordinates as [number, number];
            const text = title || "批注";
            const descHtml = desc
              ? `<div style="margin-top:4px;font-weight:normal;font-size:12px;line-height:1.45;color:#713f12;white-space:normal;">${desc}</div>`
              : "";
            L.marker(pos, {
              icon: L.divIcon({
                className: "inknote-annotation-badge",
                html: `<div style="width:180px;background:#fef08a;color:#854d0e;border:1px solid #ca8a04;border-radius:3px;padding:10px 12px;font-size:13px;font-weight:600;box-shadow:2px 3px 8px rgba(120,83,12,0.28);line-height:1.35;transform:rotate(-1deg);"><div style="display:flex;gap:5px;align-items:flex-start;"><span aria-hidden=\"true\">📌</span><span style="overflow-wrap:anywhere;">${text}</span></div>${descHtml}</div>`,
                iconAnchor: [0, 0],
              }),
            }).addTo(layerGroupRef.current!);
          }
        });
      }, []);

      const handleResizePointerDown = useCallback(
        (event: React.PointerEvent) => {
          event.preventDefault();
          event.stopPropagation();

          const el = wrapperRef.current;
          const parent = el?.parentElement;
          const box = el?.getBoundingClientRect();
          const parentWidth = parent?.getBoundingClientRect().width ?? Number.POSITIVE_INFINITY;
          const startX = event.clientX;
          const startY = event.clientY;
          const measuredWidth = box?.width ?? draftSize.width;
          const measuredHeight = box?.height ?? draftSize.height;
          const startWidth = measuredWidth || parentWidth;
          const startHeight = measuredHeight || DEFAULT_HEIGHT;
          const maxWidth = Math.max(MIN_WIDTH, parentWidth);

          const nextSize = (moveX: number, moveY: number) => ({
            width: clamp(startWidth + moveX - startX, MIN_WIDTH, maxWidth),
            height: clamp(startHeight + moveY - startY, MIN_HEIGHT, MAX_HEIGHT),
          });

          const onMove = (moveEvent: PointerEvent) => {
            setDraftSize(nextSize(moveEvent.clientX, moveEvent.clientY));
            window.requestAnimationFrame(() => mapRef.current?.invalidateSize());
          };
          const onUp = (upEvent: PointerEvent) => {
            window.removeEventListener("pointermove", onMove);
            window.removeEventListener("pointerup", onUp);
            document.body.style.userSelect = "";

            const size = nextSize(upEvent.clientX, upEvent.clientY);
            setDraftSize(size);
            latestPropsRef.current = { ...latestPropsRef.current, ...size };
            editor.updateBlock(blockRef.current, { props: size });
            window.requestAnimationFrame(() => mapRef.current?.invalidateSize());
          };

          document.body.style.userSelect = "none";
          window.addEventListener("pointermove", onMove);
          window.addEventListener("pointerup", onUp);
        },
        [draftSize.height, draftSize.width, editor],
      );

      // Initialize map instance
      useEffect(() => {
        if (!containerRef.current || mapRef.current) return;

        if (!L || !containerRef.current) return;

        const map = L.map(containerRef.current, {
          center: initialCenterRef.current ?? center,
          zoom: initialZoomRef.current ?? zoom,
          zoomControl: editable,
          attributionControl: true,
          scrollWheelZoom: editable,
          dragging: editable,
          doubleClickZoom: editable,
          touchZoom: editable,
          boxZoom: editable,
          keyboard: editable,
        });

        const marker = L.marker(initialMarkerRef.current ?? markerPosition, {
          icon: getMarkerIcon(),
          draggable: editable,
        }).addTo(map);

        const layerGroup = L.layerGroup().addTo(map);

        mapRef.current = map;
        markerRef.current = marker;
        layerGroupRef.current = layerGroup;

        const handleMoveEnd = () => {
          if (editable) persistMapState(map, marker);
        };
        const handleClick = (event: L.LeafletMouseEvent) => {
          if (!editable) return;
          marker.setLatLng(event.latlng);
          map.panTo(event.latlng);
          persistMapState(map, marker);
        };
        const handleMarkerDragEnd = () => {
          if (editable) persistMapState(map, marker);
        };

        map.on("moveend zoomend", handleMoveEnd);
        map.on("click", handleClick);
        marker.on("dragend", handleMarkerDragEnd);

        window.setTimeout(() => map.invalidateSize(), 0);

        return () => {
          map.off("moveend zoomend", handleMoveEnd);
          map.off("click", handleClick);
          marker.off("dragend", handleMarkerDragEnd);
          map.remove();
          mapRef.current = null;
          markerRef.current = null;
          layerGroupRef.current = null;
        };
      }, [editable, persistMapState]);

      // Update Tile Layer when provider or key changes
      useEffect(() => {
        const map = mapRef.current;
        if (!map) return;

        map.eachLayer((l) => {
          if (l instanceof L.TileLayer) {
            map.removeLayer(l);
          }
        });

        const isRetina = typeof window !== "undefined" && window.devicePixelRatio > 1;

        if (resolvedProviderKey === "tianditu" && tiandituKey) {
          const urls = getTiandituTileUrls(tiandituKey);
          L.tileLayer(urls.base, {
            subdomains: urls.subdomains,
            attribution: urls.attribution,
            maxZoom: 18,
          }).addTo(map);
          L.tileLayer(urls.annotation, {
            subdomains: urls.subdomains,
            attribution: urls.attribution,
            maxZoom: 18,
          }).addTo(map);
        } else if (resolvedProviderKey === "amap" || (resolvedProviderKey === "tianditu" && !tiandituKey)) {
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
      }, [resolvedProviderKey, tiandituKey]);

      // Update elements on inline map when elements change
      useEffect(() => {
        renderElementsOnInlineMap(elements);
      }, [elements, renderElementsOnInlineMap]);

      useEffect(() => {
        window.requestAnimationFrame(() => mapRef.current?.invalidateSize());
      }, [draftSize.height, draftSize.width]);

      useEffect(() => {
        const map = mapRef.current;
        const marker = markerRef.current;
        if (!map || !marker) return;

        marker.setLatLng(markerPosition);
        if (Math.abs(map.getZoom() - zoom) > 0) {
          map.setView(center, zoom, { animate: false });
        } else {
          map.panTo(center, { animate: false });
        }
      }, [center, markerPosition, zoom]);

      // Save settings changes
      const handleSaveSettings = (newProvider: MapProvider, newKey: string) => {
        const nextProps = {
          ...latestPropsRef.current,
          provider: newProvider,
          tiandituKey: newKey,
        };
        latestPropsRef.current = nextProps;
        editor.updateBlock(blockRef.current, { props: nextProps });
      };

      // Save fullscreen editor changes
      const handleSaveFullscreen = (
        newElements: MapElement[],
        newCenter: [number, number],
        newZoom: number,
        newProvider: MapProvider,
      ) => {
        const nextProps = {
          ...latestPropsRef.current,
          lat: newCenter[0],
          lng: newCenter[1],
          zoom: newZoom,
          markerLat: newCenter[0],
          markerLng: newCenter[1],
          provider: newProvider,
          elements: JSON.stringify(newElements),
        };
        latestPropsRef.current = nextProps;
        editor.updateBlock(blockRef.current, { props: nextProps });
      };

      // Count element summary
      const routeCount = elements.filter((e) => e.type === "polyline").length;
      const polygonCount = elements.filter((e) => e.type === "polygon").length;
      const annotationCount = elements.filter((e) => e.type === "annotation" || e.type === "marker").length;

      const providerBadgeText =
        resolvedProviderKey === "tianditu" && tiandituKey
          ? "🇨🇳 天地图"
          : resolvedProviderKey === "amap" || (providerSetting === "tianditu" && !tiandituKey)
          ? "🇨🇳 高德地图"
          : "🗺️ OSM";

      return (
        <div
          ref={wrapperRef}
          className="group/diagram relative my-1 max-w-full overflow-hidden rounded-lg border border-outline-variant/20 bg-surface shadow-sm"
          style={{
            width: draftSize.width ? draftSize.width : "100%",
          }}
        >
          <style>{`
            .inknote-map-marker {
              border: 0;
              background: transparent;
            }
            .inknote-map-pin {
              display: block;
              font-size: 32px;
              line-height: 40px;
              filter: drop-shadow(0 3px 3px rgba(15, 23, 42, .38)) drop-shadow(0 0 7px var(--pin-color, #2563eb));
              transform-origin: 50% 100%;
            }
            .inknote-map-pin.is-selected { transform: scale(1.16); }
            .inknote-map-glow-line,
            .inknote-map-glow-polygon {
              filter: drop-shadow(0 0 3px currentColor) drop-shadow(0 0 8px currentColor);
            }
            .inknote-map-route-node {
              filter: drop-shadow(0 0 5px currentColor);
            }
          `}</style>

          {/* Header */}
          <div className="flex items-center gap-2 border-b border-outline-variant/20 bg-surface-container/60 px-3 py-1.5 text-xs text-on-surface-variant">
            <span className="select-none font-mono text-[11px] text-on-surface-variant/50">
              Leaflet Map
            </span>
            <span className="rounded bg-surface-container-high px-1.5 py-0.5 font-mono text-[10px] text-on-surface-variant/70">
              {providerBadgeText}
            </span>

            <span className="truncate text-[11px] text-on-surface-variant/60">
              {formatCoord(finiteNumber(block.props.markerLat, DEFAULT_LAT))},{" "}
              {formatCoord(finiteNumber(block.props.markerLng, DEFAULT_LNG))}
            </span>

            {/* Element summary badge */}
            {(routeCount > 0 || polygonCount > 0 || annotationCount > 0) && (
              <span className="hidden sm:inline-flex items-center gap-1 font-mono text-[10px] text-primary bg-primary/10 px-2 py-0.5 rounded-full border border-primary/20">
                {routeCount > 0 && <span>🛣️ {routeCount} 线路</span>}
                {polygonCount > 0 && <span>📐 {polygonCount} 圈地</span>}
                {annotationCount > 0 && <span>📌 {annotationCount} 标记</span>}
              </span>
            )}

            {/* Action buttons */}
            <div className="ml-auto flex items-center gap-1">
              <button
                type="button"
                onClick={() => setShowFullscreen(true)}
                className="flex items-center gap-1 rounded bg-primary/10 hover:bg-primary/20 px-2 py-1 text-[11px] font-medium text-primary transition-colors"
                title="全屏规划与编辑"
              >
                ⤢ 全屏编辑
              </button>
              <button
                type="button"
                onClick={() => setShowSettings(true)}
                className="rounded p-1 text-on-surface-variant/60 hover:bg-surface-container-high hover:text-on-surface"
                title="地图设置"
              >
                ⚙️
              </button>
            </div>
          </div>

          {/* Missing Tianditu Key Notice Banner */}
          {providerSetting === "tianditu" && !tiandituKey && (
            <div className="flex items-center justify-between bg-amber-500/10 border-b border-amber-500/20 px-3 py-1 text-[11px] text-amber-600 dark:text-amber-300">
              <span>⚠️ 天地图需要 API Key 才能展示。已自动为您展示高德底图。</span>
              <button
                type="button"
                onClick={() => setShowSettings(true)}
                className="underline hover:text-amber-700 dark:hover:text-amber-200 font-medium"
              >
                配置 Key
              </button>
            </div>
          )}

          {/* Map canvas */}
          <div
            ref={containerRef}
            className="w-full bg-surface-container-low"
            style={{ height: draftSize.height, display: showFullscreen || showSettings ? "none" : "block" }}
          />

          {editable && <ResizeHandle onPointerDown={handleResizePointerDown} />}

          {/* Modals */}
          <MapSettingsModal
            open={showSettings}
            onClose={() => setShowSettings(false)}
            provider={providerSetting}
            tiandituKey={tiandituKey}
            onSave={handleSaveSettings}
          />

          <MapFullscreenEditor
            open={showFullscreen}
            onClose={() => setShowFullscreen(false)}
            initialCenter={[
              finiteNumber(block.props.lat, DEFAULT_LAT),
              finiteNumber(block.props.lng, DEFAULT_LNG),
            ]}
            initialZoom={zoom}
            initialElements={elements}
            provider={providerSetting}
            tiandituKey={tiandituKey}
            onSave={handleSaveFullscreen}
          />
        </div>
      );
    }, BLOCK_TYPE),
  },
)();
