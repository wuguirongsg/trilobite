import type { RefObject } from "react";
import { createPortal } from "react-dom";
import { CANDIDATE_FONTS, getDisplayName, getFontLabel } from "../../lib/fontList";

interface FontPickerProps {
  pickerRef: RefObject<HTMLDivElement>;
  btnRef: RefObject<HTMLButtonElement>;
  search: string;
  onSearchChange: (value: string) => void;
  onClose: () => void;
  installedFonts: string[];
  selectedFamily: string | undefined;
  onSelectFamily: (family: string | undefined) => void;
}

/** 字体选择浮层（固定定位到按钮下方，portal 到 body）。AnnotationLayer 工具栏的「字体」弹层。 */
export default function FontPicker({
  pickerRef,
  btnRef,
  search,
  onSearchChange,
  onClose,
  installedFonts,
  selectedFamily,
  onSelectFamily,
}: FontPickerProps) {
  const filteredFonts = search.trim()
    ? installedFonts.filter((f) => {
        const q = search.toLowerCase();
        return (
          getDisplayName(f).toLowerCase().includes(q) ||
          getFontLabel(f, CANDIDATE_FONTS).toLowerCase().includes(q) ||
          f.toLowerCase().includes(q)
        );
      })
    : installedFonts;

  return createPortal(
    <div
      ref={pickerRef}
      className="annotation-font-picker"
      style={{
        position: "fixed",
        top: `${(btnRef.current?.getBoundingClientRect().bottom ?? 0) + 6}px`,
        left: `${Math.min(
          btnRef.current?.getBoundingClientRect().left ?? 0,
          window.innerWidth - 270,
        )}px`,
        zIndex: 9999,
      }}
    >
      <div className="annotation-font-picker-search">
        <input
          autoFocus
          type="text"
          placeholder="搜索字体…"
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
          onPointerDown={(e) => e.stopPropagation()}
          onClick={(e) => e.stopPropagation()}
          onKeyDown={(e) => { if (e.key === "Escape") onClose(); e.stopPropagation(); }}
        />
      </div>
      <div className="annotation-font-picker-list">
        {selectedFamily && (
          <button
            type="button"
            className="annotation-font-item is-reset"
            onClick={() => onSelectFamily(undefined)}
          >
            默认字体
          </button>
        )}
        {filteredFonts.map((family) => (
          <button
            key={family}
            type="button"
            className={`annotation-font-item ${selectedFamily === family ? "is-active" : ""}`}
            style={{ fontFamily: `"${family}", system-ui` }}
            onClick={() => onSelectFamily(family)}
          >
            <span className="annotation-font-item-name">{getDisplayName(family)}</span>
            <span className="annotation-font-item-preview">永 Aa</span>
          </button>
        ))}
        {installedFonts.length === 0 && (
          <div className="annotation-font-picker-empty">正在加载字体…</div>
        )}
        {installedFonts.length > 0 && filteredFonts.length === 0 && (
          <div className="annotation-font-picker-empty">未找到匹配字体</div>
        )}
      </div>
    </div>,
    document.body,
  );
}
