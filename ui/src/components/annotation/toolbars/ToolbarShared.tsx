import { type Dispatch, type SetStateAction, useState, useEffect, useRef } from "react";
import {
  Bold,
  BringToFront,
  Plus,
  Redo2,
  SendToBack,
  Undo2,
  Paintbrush,
  Square,
  PlusCircle,
  MinusCircle,
} from "lucide-react";
import { CANDIDATE_FONTS, getFontLabel } from "../../../lib/fontList";
import { useHandwritingStore } from "../../../stores/handwritingStore";
import type { AnnotationTool } from "../types";
import { COLORS, LINE_STYLES, TEXT_SIZES, WIDTHS, type ToolButtonDef } from "../constants";
import type { AnnotationToolbarSharedProps } from "./toolbarTypes";

interface ToolbarToolButtonsProps {
  tools: ToolButtonDef[];
  tool: AnnotationTool;
  setTool: Dispatch<SetStateAction<AnnotationTool>>;
  disabled: boolean | undefined;
  invalid: boolean;
  trailing?: React.ReactNode;
}

export function ToolbarToolButtons({
  tools,
  tool,
  setTool,
  disabled,
  invalid,
  trailing,
}: ToolbarToolButtonsProps) {
  return (
    <div className="annotation-toolbar-group">
      {tools.map(({ id, icon: Icon, label }) => (
        <button
          key={id}
          type="button"
          className={`annotation-icon-button ${tool === id ? "is-active" : ""}`}
          onClick={() => setTool(id)}
          disabled={disabled || invalid}
          title={label}
        >
          <Icon size={15} />
        </button>
      ))}
      {trailing}
    </div>
  );
}

export function ToolbarColorPicker({
  tool,
  disabled,
  invalid,
  color,
  colorPickerRef,
  colorPickerOpen,
  setColorPickerOpen,
  handleColorChange,
}: Pick<
  AnnotationToolbarSharedProps,
  | "tool"
  | "disabled"
  | "invalid"
  | "color"
  | "colorPickerRef"
  | "colorPickerOpen"
  | "setColorPickerOpen"
  | "handleColorChange"
>) {
  const customColors = useHandwritingStore((s) => s.customColors);
  const addCustomColor = useHandwritingStore((s) => s.addCustomColor);

  if (tool === "eraser") return null;

  return (
    <div
      ref={colorPickerRef}
      className="annotation-toolbar-group"
      style={{ position: "relative" }}
    >
      <button
        type="button"
        className="annotation-icon-button"
        onClick={() => setColorPickerOpen((v) => !v)}
        disabled={disabled || invalid}
        title="颜色"
        style={{ padding: 4 }}
      >
        <span
          style={{
            width: 14,
            height: 14,
            borderRadius: "50%",
            backgroundColor: color,
            display: "block",
            border: "1.5px solid rgba(0,0,0,0.18)",
            flexShrink: 0,
          }}
        />
      </button>
      {colorPickerOpen && (
        <div className="annotation-color-popover">
          {[...COLORS, ...customColors].map((item) => (
            <button
              key={item}
              type="button"
              className={`annotation-color ${color === item ? "is-active" : ""}`}
              style={{ backgroundColor: item }}
              onClick={() => {
                handleColorChange(item);
                setColorPickerOpen(false);
              }}
              title={item}
            />
          ))}
          <label
            className="annotation-icon-button"
            title="自定义颜色"
            style={{ position: "relative", cursor: "pointer" }}
          >
            <Plus size={13} />
            <input
              type="color"
              style={{
                position: "absolute",
                inset: 0,
                opacity: 0,
                width: "100%",
                height: "100%",
                cursor: "inherit",
                padding: 0,
                border: "none",
              }}
              onChange={(e) => {
                handleColorChange(e.target.value);
              }}
              onBlur={(e) => {
                addCustomColor(e.target.value);
                setTimeout(() => setColorPickerOpen(false), 80);
              }}
            />
          </label>
        </div>
      )}
    </div>
  );
}

export function ToolbarWidthControls({
  showWidth,
  width,
  setWidth,
  handleWidthChange,
  disabled,
  invalid,
}: Pick<
  AnnotationToolbarSharedProps,
  "showWidth" | "width" | "setWidth" | "handleWidthChange" | "disabled" | "invalid"
>) {
  if (!showWidth) return null;

  return (
    <div className="annotation-toolbar-group">
      {WIDTHS.map((item) => (
        <button
          key={item}
          type="button"
          className={`annotation-width ${width === item ? "is-active" : ""}`}
          onClick={() => handleWidthChange?.(item) ?? setWidth(item)}
          disabled={disabled || invalid}
          title={`${item}px`}
        >
          <span style={{ width: item * 2, height: item }} />
        </button>
      ))}
    </div>
  );
}

export function ToolbarLineStyleControls({
  showLineStyle,
  lineStyle,
  setLineStyle,
  disabled,
  invalid,
}: Pick<
  AnnotationToolbarSharedProps,
  "showLineStyle" | "lineStyle" | "setLineStyle" | "disabled" | "invalid"
>) {
  if (!showLineStyle) return null;

  return (
    <div className="annotation-toolbar-group">
      {LINE_STYLES.map((item) => (
        <button
          key={item.id}
          type="button"
          className={`annotation-line-style ${lineStyle === item.id ? "is-active" : ""}`}
          onClick={() => setLineStyle(item.id)}
          disabled={disabled || invalid}
          title={item.label}
        >
          <span className={`annotation-line-style-preview is-${item.id}`}>
            {item.id === "wavy" ? "〰" : null}
          </span>
        </button>
      ))}
    </div>
  );
}

export function ToolbarTextFormatControls({
  showTextFormat,
  showTextFormatForSelected,
  textFontSize,
  handleTextFontSize,
  textBold,
  handleTextBold,
  fontBtnRef,
  fontPickerOpen,
  setFontPickerOpen,
  textFontFamily,
  disabled,
  invalid,
}: Pick<
  AnnotationToolbarSharedProps,
  | "showTextFormat"
  | "showTextFormatForSelected"
  | "textFontSize"
  | "handleTextFontSize"
  | "textBold"
  | "handleTextBold"
  | "fontBtnRef"
  | "fontPickerOpen"
  | "setFontPickerOpen"
  | "textFontFamily"
  | "disabled"
  | "invalid"
>) {
  if (!showTextFormat && !showTextFormatForSelected) return null;

  return (
    <div className="annotation-toolbar-group">
      {TEXT_SIZES.map((size) => (
        <button
          key={size}
          type="button"
          className={`annotation-text-size-btn ${textFontSize === size ? "is-active" : ""}`}
          onClick={() => handleTextFontSize(size)}
          disabled={disabled || invalid}
          title={`${size}px`}
        >
          {size}
        </button>
      ))}
      <button
        type="button"
        className={`annotation-icon-button ${textBold ? "is-active" : ""}`}
        onClick={() => handleTextBold(!textBold)}
        disabled={disabled || invalid}
        title="加粗"
      >
        <Bold size={14} strokeWidth={textBold ? 3 : 2} />
      </button>
      <button
        ref={fontBtnRef}
        type="button"
        className={`annotation-font-btn ${fontPickerOpen ? "is-active" : ""}`}
        onClick={() => setFontPickerOpen((v) => !v)}
        disabled={disabled || invalid}
        title="字体"
      >
        <span style={{ fontFamily: textFontFamily ? `"${textFontFamily}"` : undefined }}>
          {textFontFamily ? getFontLabel(textFontFamily, CANDIDATE_FONTS) : "字体"}
        </span>
      </button>
    </div>
  );
}

export function ToolbarLayerControls({
  showLayerControls,
  bringToFront,
  sendToBack,
  disabled,
  invalid,
}: Pick<
  AnnotationToolbarSharedProps,
  "showLayerControls" | "bringToFront" | "sendToBack" | "disabled" | "invalid"
>) {
  if (!showLayerControls) return null;

  return (
    <div className="annotation-toolbar-group">
      <button
        type="button"
        className="annotation-icon-button"
        onClick={bringToFront}
        disabled={disabled || invalid}
        title="移到最前"
      >
        <BringToFront size={15} />
      </button>
      <button
        type="button"
        className="annotation-icon-button"
        onClick={sendToBack}
        disabled={disabled || invalid}
        title="移到最后"
      >
        <SendToBack size={15} />
      </button>
    </div>
  );
}

export function ToolbarUndoRedo({
  undo,
  redo,
  undoCount,
  redoCount,
  disabled,
  invalid,
  trailing,
}: Pick<
  AnnotationToolbarSharedProps,
  "undo" | "redo" | "undoCount" | "redoCount" | "disabled" | "invalid"
> & { trailing?: React.ReactNode }) {
  return (
    <div className="annotation-toolbar-group">
      <button
        type="button"
        className="annotation-icon-button"
        onClick={undo}
        disabled={!undoCount || disabled || invalid}
        title="撤销"
      >
        <Undo2 size={15} />
      </button>
      <button
        type="button"
        className="annotation-icon-button"
        onClick={redo}
        disabled={!redoCount || disabled || invalid}
        title="重做"
      >
        <Redo2 size={15} />
      </button>
      {trailing}
    </div>
  );
}

export function AnnotationToolbarShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="annotation-toolbar" style={{ pointerEvents: "auto" }}>
      {children}
    </div>
  );
}

export function ToolbarTextBorderBgControls({
  backgroundColor = "#ffe77a",
  handleBackgroundColorChange,
  backgroundStyle = "none",
  handleBackgroundStyleChange,
  borderColor = "#d8b23d",
  handleBorderColorChange,
  borderStyle = "none",
  handleBorderStyleChange,
  borderWidth = 1,
  handleBorderWidthChange,
  disabled,
  invalid,
}: Pick<
  AnnotationToolbarSharedProps,
  | "backgroundColor"
  | "handleBackgroundColorChange"
  | "backgroundStyle"
  | "handleBackgroundStyleChange"
  | "borderColor"
  | "handleBorderColorChange"
  | "borderStyle"
  | "handleBorderStyleChange"
  | "borderWidth"
  | "handleBorderWidthChange"
  | "disabled"
  | "invalid"
>) {
  const [bgPickerOpen, setBgPickerOpen] = useState(false);
  const [borderPickerOpen, setBorderPickerOpen] = useState(false);
  const bgPickerRef = useRef<HTMLDivElement>(null);
  const borderPickerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!bgPickerOpen && !borderPickerOpen) return;
    const handler = (e: MouseEvent) => {
      if (bgPickerOpen && bgPickerRef.current && !bgPickerRef.current.contains(e.target as Node)) {
        setBgPickerOpen(false);
      }
      if (borderPickerOpen && borderPickerRef.current && !borderPickerRef.current.contains(e.target as Node)) {
        setBorderPickerOpen(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [bgPickerOpen, borderPickerOpen]);

  const bgStyles: { id: "none" | "solid" | "grid" | "slash"; label: string }[] = [
    { id: "none", label: "无" },
    { id: "solid", label: "纯色" },
    { id: "grid", label: "网格" },
    { id: "slash", label: "斜杠" },
  ];

  const borderStyles: { id: "none" | "solid" | "dashed" | "dotted"; label: string }[] = [
    { id: "none", label: "无" },
    { id: "solid", label: "实线" },
    { id: "dashed", label: "虚线" },
    { id: "dotted", label: "点线" },
  ];

  const colors = ["#ffe77a", "#ffd1d1", "#d1f9d1", "#d1e4ff", "#e8d1ff", "#ffffff", "#1f2937", "#2563eb", "#16803c"];

  return (
    <div className="annotation-toolbar-group">
      <div ref={bgPickerRef} style={{ position: "relative" }}>
        <button
          type="button"
          className="annotation-icon-button"
          style={{ display: "inline-flex", alignItems: "center", width: "auto", minWidth: "46px", padding: "0 6px", gap: "2px" }}
          onClick={() => setBgPickerOpen(!bgPickerOpen)}
          disabled={disabled || invalid}
          title="背景样式"
        >
          <Paintbrush size={14} />
          <span style={{ fontSize: 10 }}>背景</span>
        </button>
        {bgPickerOpen && (
          <div className="annotation-color-popover" style={{ padding: 8, minWidth: 180 }}>
            <div style={{ fontSize: 11, fontWeight: "bold", marginBottom: 6, color: "var(--color-on-surface-variant, #49454f)" }}>背景样式</div>
            <div style={{ display: "flex", gap: 4, marginBottom: 8, flexWrap: "wrap" }}>
              {bgStyles.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`annotation-text-size-btn ${backgroundStyle === item.id ? "is-active" : ""}`}
                  style={{ padding: "2px 8px", fontSize: 10, height: 20, width: "auto", minWidth: "32px", whiteSpace: "nowrap" }}
                  onClick={() => {
                    handleBackgroundStyleChange?.(item.id);
                  }}
                >
                  {item.label}
                </button>
              ))}
            </div>
            {backgroundStyle !== "none" && (
              <>
                <div style={{ fontSize: 11, fontWeight: "bold", marginBottom: 6, color: "var(--color-on-surface-variant, #49454f)" }}>背景颜色</div>
                <div style={{ display: "flex", gap: 4, flexWrap: "wrap", maxWidth: 144 }}>
                  {colors.map((c) => (
                    <button
                      key={c}
                      type="button"
                      style={{
                        width: 16,
                        height: 16,
                        borderRadius: "50%",
                        backgroundColor: c,
                        border: backgroundColor === c ? "2px solid var(--color-primary, #6750a4)" : "1px solid rgba(0,0,0,0.18)",
                        cursor: "pointer",
                      }}
                      onClick={() => handleBackgroundColorChange?.(c)}
                    />
                  ))}
                </div>
              </>
            )}
          </div>
        )}
      </div>

      <div ref={borderPickerRef} style={{ position: "relative" }}>
        <button
          type="button"
          className="annotation-icon-button"
          style={{ display: "inline-flex", alignItems: "center", width: "auto", minWidth: "46px", padding: "0 6px", gap: "2px" }}
          onClick={() => setBorderPickerOpen(!borderPickerOpen)}
          disabled={disabled || invalid}
          title="边框样式"
        >
          <Square size={14} />
          <span style={{ fontSize: 10 }}>边框</span>
        </button>
        {borderPickerOpen && (
          <div className="annotation-color-popover" style={{ padding: 8, minWidth: 180 }}>
            <div style={{ fontSize: 11, fontWeight: "bold", marginBottom: 6, color: "var(--color-on-surface-variant, #49454f)" }}>边框样式</div>
            <div style={{ display: "flex", gap: 4, marginBottom: 8, flexWrap: "wrap" }}>
              {borderStyles.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`annotation-text-size-btn ${borderStyle === item.id ? "is-active" : ""}`}
                  style={{ padding: "2px 8px", fontSize: 10, height: 20, width: "auto", minWidth: "32px", whiteSpace: "nowrap" }}
                  onClick={() => handleBorderStyleChange?.(item.id)}
                >
                  {item.label}
                </button>
              ))}
            </div>
            {borderStyle !== "none" && (
              <>
                <div style={{ fontSize: 11, fontWeight: "bold", marginBottom: 6, color: "var(--color-on-surface-variant, #49454f)" }}>边框宽度</div>
                <div style={{ display: "flex", gap: 4, marginBottom: 8 }}>
                  {[1, 2, 4].map((w) => (
                    <button
                      key={w}
                      type="button"
                      className={`annotation-text-size-btn ${borderWidth === w ? "is-active" : ""}`}
                      style={{ padding: "2px 6px", fontSize: 10, height: 20 }}
                      onClick={() => handleBorderWidthChange?.(w)}
                    >
                      {w}px
                    </button>
                  ))}
                </div>
                <div style={{ fontSize: 11, fontWeight: "bold", marginBottom: 6, color: "var(--color-on-surface-variant, #49454f)" }}>边框颜色</div>
                <div style={{ display: "flex", gap: 4, flexWrap: "wrap", maxWidth: 144 }}>
                  {colors.map((c) => (
                    <button
                      key={c}
                      type="button"
                      style={{
                        width: 16,
                        height: 16,
                        borderRadius: "50%",
                        backgroundColor: c,
                        border: borderColor === c ? "2px solid var(--color-primary, #6750a4)" : "1px solid rgba(0,0,0,0.18)",
                        cursor: "pointer",
                      }}
                      onClick={() => handleBorderColorChange?.(c)}
                    />
                  ))}
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export function ToolbarTableControls({
  isTableSelected,
  handleAddRow,
  handleRemoveRow,
  handleAddCol,
  handleRemoveCol,
  disabled,
  invalid,
}: Pick<
  AnnotationToolbarSharedProps,
  | "isTableSelected"
  | "handleAddRow"
  | "handleRemoveRow"
  | "handleAddCol"
  | "handleRemoveCol"
  | "disabled"
  | "invalid"
>) {
  if (!isTableSelected) return null;

  return (
    <div className="annotation-toolbar-group">
      <div style={{ display: "inline-flex", alignItems: "center", gap: 3 }}>
        <span style={{ fontSize: 10, color: "var(--color-on-surface-variant, #49454f)", marginRight: 2 }}>行:</span>
        <button
          type="button"
          className="annotation-icon-button"
          onClick={handleAddRow}
          disabled={disabled || invalid}
          title="增加一行"
        >
          <PlusCircle size={14} />
        </button>
        <button
          type="button"
          className="annotation-icon-button"
          onClick={handleRemoveRow}
          disabled={disabled || invalid}
          title="减少一行"
        >
          <MinusCircle size={14} />
        </button>
      </div>
      <div style={{ display: "inline-flex", alignItems: "center", gap: 3, marginLeft: 4 }}>
        <span style={{ fontSize: 10, color: "var(--color-on-surface-variant, #49454f)", marginRight: 2 }}>列:</span>
        <button
          type="button"
          className="annotation-icon-button"
          onClick={handleAddCol}
          disabled={disabled || invalid}
          title="增加一列"
        >
          <PlusCircle size={14} />
        </button>
        <button
          type="button"
          className="annotation-icon-button"
          onClick={handleRemoveCol}
          disabled={disabled || invalid}
          title="减少一列"
        >
          <MinusCircle size={14} />
        </button>
      </div>
    </div>
  );
}
