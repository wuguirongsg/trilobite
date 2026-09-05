import { describe, expect, it } from "vitest";
import {
  calculatePolylineDistance,
  calculatePolygonArea,
  detectDefaultProvider,
  formatArea,
  formatDistance,
  getDistanceBetween,
  getTiandituTileUrls,
  resolveProvider,
} from "../../../plugins/map/src/mapGeoUtils";

describe("mapGeoUtils", () => {
  it("should calculate distance between two coordinates", () => {
    const Beijing: [number, number] = [39.9042, 116.4074];
    const Shanghai: [number, number] = [31.2304, 121.4737];
    const dist = getDistanceBetween(Beijing, Shanghai);
    expect(dist).toBeGreaterThan(1000000);
    expect(dist).toBeLessThan(1150000);
    expect(formatDistance(dist)).toMatch(/km$/);
  });

  it("should calculate polyline distance correctly", () => {
    const points: [number, number][] = [
      [39.9042, 116.4074],
      [39.9142, 116.4074],
      [39.9142, 116.4174],
    ];
    const totalDist = calculatePolylineDistance(points);
    expect(totalDist).toBeGreaterThan(1500);
    expect(formatDistance(totalDist)).toContain("km");
  });

  it("should calculate polygon geodesic area correctly", () => {
    const square: [number, number][] = [
      [39.9000, 116.4000],
      [39.9100, 116.4000],
      [39.9100, 116.4100],
      [39.9000, 116.4100],
    ];
    const area = calculatePolygonArea(square);
    expect(area).toBeGreaterThan(800000);
    expect(area).toBeLessThan(1100000);
    expect(formatArea(area)).toContain("km²");
  });

  it("should auto-detect language provider", () => {
    const provider = detectDefaultProvider();
    expect(["tianditu", "osm"]).toContain(provider);
    expect(resolveProvider("auto")).toBe(provider);
    expect(resolveProvider("tianditu")).toBe("tianditu");
    expect(resolveProvider("osm")).toBe("osm");
  });

  it("should build Tianditu tile URLs with key", () => {
    const urls = getTiandituTileUrls("my-test-key");
    expect(urls.base).toContain("&tk=my-test-key");
    expect(urls.annotation).toContain("&tk=my-test-key");
    expect(urls.subdomains.length).toBeGreaterThan(0);
  });
});
