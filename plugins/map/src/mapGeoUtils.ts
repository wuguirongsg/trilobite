export type MapProvider = "auto" | "tianditu" | "amap" | "osm";

export interface MapElementMeta {
  title?: string;
  description?: string;
  distance?: number; // total distance in meters
  area?: number;     // enclosed area in square meters
  color?: string;
  category?: string;
}

export interface MapElement {
  id: string;
  type: "marker" | "polyline" | "polygon" | "annotation";
  // marker/annotation: [lat, lng]; polyline/polygon: [[lat, lng], [lat, lng], ...]
  coordinates: [number, number] | [number, number][];
  meta?: MapElementMeta;
}

/**
 * Detect system language and return default tile provider.
 */
export function detectDefaultProvider(hasTiandituKey = false): "tianditu" | "amap" | "osm" {
  if (typeof navigator !== "undefined" && navigator.language) {
    const lang = navigator.language.toLowerCase();
    if (lang.startsWith("zh")) {
      return hasTiandituKey ? "tianditu" : "amap";
    }
  }
  return "osm";
}

/**
 * Resolve provider option to concrete provider key.
 */
export function resolveProvider(
  providerSetting: MapProvider,
  tiandituKey?: string,
): "tianditu" | "amap" | "osm" {
  const hasKey = Boolean(tiandituKey && tiandituKey.trim().length > 0);
  if (providerSetting === "auto") {
    return detectDefaultProvider(hasKey);
  }
  return providerSetting;
}

const EARTH_RADIUS = 6371008.8; // Earth radius in meters

function toRad(deg: number): number {
  return (deg * Math.PI) / 180;
}

/**
 * Calculate distance between two lat/lng coordinates in meters.
 */
export function getDistanceBetween(p1: [number, number], p2: [number, number]): number {
  const radLat1 = toRad(p1[0]);
  const radLat2 = toRad(p2[0]);
  const deltaLat = toRad(p2[0] - p1[0]);
  const deltaLng = toRad(p2[1] - p1[1]);

  const a =
    Math.sin(deltaLat / 2) * Math.sin(deltaLat / 2) +
    Math.cos(radLat1) * Math.cos(radLat2) * Math.sin(deltaLng / 2) * Math.sin(deltaLng / 2);
  const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));

  return EARTH_RADIUS * c;
}

/**
 * Calculate total path length for polyline in meters.
 */
export function calculatePolylineDistance(coords: [number, number][]): number {
  if (!coords || coords.length < 2) return 0;
  let total = 0;
  for (let i = 0; i < coords.length - 1; i++) {
    total += getDistanceBetween(coords[i], coords[i + 1]);
  }
  return total;
}

/**
 * Calculate geodesic area of polygon in square meters.
 */
export function calculatePolygonArea(coords: [number, number][]): number {
  if (!coords || coords.length < 3) return 0;

  let totalArea = 0;
  const len = coords.length;

  for (let i = 0; i < len; i++) {
    const p1 = coords[i];
    const p2 = coords[(i + 1) % len];

    const tan1 = Math.tan((toRad(90 - p1[0])) / 2);
    const tan2 = Math.tan((toRad(90 - p2[0])) / 2);
    const deltaLng = toRad(p2[1] - p1[1]);

    const colatitudeMid = (toRad(90 - p1[0]) + toRad(90 - p2[0])) / 2;
    const tanMid = Math.tan(colatitudeMid / 2);

    if (tan1 !== 0 && tan2 !== 0 && tanMid !== 0) {
      const area = 2 * Math.atan2(tan1 * tan2 * Math.sin(deltaLng), 1 + tan1 * tan2 * Math.cos(deltaLng));
      totalArea += area;
    }
  }

  const result = Math.abs(totalArea * EARTH_RADIUS * EARTH_RADIUS);
  return result;
}

/**
 * Format meters to human-readable distance (m / km).
 */
export function formatDistance(meters: number): string {
  if (meters < 1000) {
    return `${Math.round(meters)} m`;
  }
  return `${(meters / 1000).toFixed(2)} km`;
}

/**
 * Format square meters to human-readable area (m², km², 亩).
 */
export function formatArea(sqMeters: number): string {
  if (sqMeters < 10000) {
    const mu = (sqMeters / 666.6667).toFixed(1);
    return `${Math.round(sqMeters)} m² (${mu} 亩)`;
  }
  const sqKm = (sqMeters / 1000000).toFixed(2);
  const mu = (sqMeters / 666.6667).toFixed(0);
  return `${sqKm} km² (${mu} 亩)`;
}

export const OSM_TILE_URL = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
export const OSM_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

export const AMAP_TILE_URL =
  "https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}";
export const AMAP_RETINA_TILE_URL =
  "https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=2&style=8&x={x}&y={y}&z={z}";
export const AMAP_SUBDOMAINS = ["1", "2", "3", "4"];
export const AMAP_ATTRIBUTION = '&copy; <a href="https://ditu.amap.com/">高德地图 AMap</a>';

// Tianditu Tile URLs (XYZ DataServer format)
export function getTiandituTileUrls(apiKey?: string) {
  const keyParam = apiKey && apiKey.trim().length > 0 ? apiKey.trim() : "";
  return {
    base: `https://t{s}.tianditu.gov.cn/DataServer?T=vec_w&x={x}&y={y}&l={z}&tk=${keyParam}`,
    annotation: `https://t{s}.tianditu.gov.cn/DataServer?T=cva_w&x={x}&y={y}&l={z}&tk=${keyParam}`,
    subdomains: ["0", "1", "2", "3", "4", "5", "6", "7"],
    attribution: '&copy; <a href="http://www.tianditu.gov.cn">天地图 Tianditu</a>',
  };
}
