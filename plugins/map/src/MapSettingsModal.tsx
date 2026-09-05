import React, { useState } from "react";
import { createPortal } from "@inknote/plugin-host";
import type { MapProvider } from "./mapGeoUtils";

interface MapSettingsModalProps {
  open: boolean;
  onClose: () => void;
  provider: MapProvider;
  tiandituKey: string;
  onSave: (newProvider: MapProvider, newKey: string) => void;
}

export const MapSettingsModal: React.FC<MapSettingsModalProps> = ({
  open,
  onClose,
  provider,
  tiandituKey,
  onSave,
}) => {
  const [draftProvider, setDraftProvider] = useState<MapProvider>(provider);
  const [draftKey, setDraftKey] = useState<string>(tiandituKey);

  if (!open) return null;

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    onSave(draftProvider, draftKey);
    onClose();
  };

  return createPortal(
    <div className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm">
      <div
        className="w-full max-w-md rounded-xl border border-outline-variant/30 bg-surface p-6 shadow-2xl text-on-surface"
        role="dialog"
        aria-modal="true"
      >
        <div className="flex items-center justify-between border-b border-outline-variant/20 pb-3">
          <h3 className="text-base font-semibold text-on-surface">地图图源与偏好设置</h3>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-on-surface-variant/60 hover:bg-surface-container-high hover:text-on-surface"
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleSave} className="mt-4 space-y-4">
          <div>
            <label className="block text-xs font-medium text-on-surface-variant mb-1">
              默认地图图源 (Tile Provider)
            </label>
            <select
              value={draftProvider}
              onChange={(e) => setDraftProvider(e.target.value as MapProvider)}
              className="w-full rounded-lg border border-outline-variant/40 bg-surface-container-low px-3 py-2 text-sm text-on-surface focus:border-primary focus:outline-none"
            >
              <option value="auto">🌐 自动识别（中文默认高德/天地图，英文默认 OSM）</option>
              <option value="amap">🇨🇳 高德地图 (AMap · 无需 Key 推荐国内使用)</option>
              <option value="tianditu">🇨🇳 天地图 (Tianditu WMTS · 需 API Key)</option>
              <option value="osm">🗺️ OpenStreetMap (OSM 国际通用)</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-on-surface-variant mb-1">
              天地图 API 密钥 (Key) <span className="text-amber-600 dark:text-amber-400 font-normal">(天地图强校验 Required)</span>
            </label>
            <input
              type="text"
              value={draftKey}
              onChange={(e) => setDraftKey(e.target.value)}
              placeholder="请输入您的天地图 Key (例如: 785d...)"
              className="w-full rounded-lg border border-outline-variant/40 bg-surface-container-low px-3 py-2 text-sm text-on-surface focus:border-primary focus:outline-none font-mono"
            />
            <p className="mt-1.5 text-[11px] text-on-surface-variant/70 leading-relaxed">
              💡 **提示**：国家天地图官方自 2019 年起强制要求带 Key 访问，未填写 Key 会返回 403 导致灰屏。<br />
              无 Key 时可直接选择 <strong>高德地图 (AMap)</strong> 或前往 <a href="https://console.tianditu.gov.cn/" target="_blank" rel="noreferrer" className="text-primary underline">console.tianditu.gov.cn</a> 免费申请 Key。
            </p>
          </div>

          <div className="flex justify-end gap-2 pt-3 border-t border-outline-variant/20">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg px-4 py-2 text-xs font-medium text-on-surface-variant hover:bg-surface-container-high"
            >
              取消
            </button>
            <button
              type="submit"
              className="rounded-lg bg-primary px-4 py-2 text-xs font-medium text-on-primary shadow hover:bg-primary/90"
            >
              保存设置
            </button>
          </div>
        </form>
      </div>
    </div>,
    document.body,
  );
};
