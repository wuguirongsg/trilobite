import { ImageIcon, Minus, Plus, Shapes } from "lucide-react";
import { useMemo, useState } from "react";
import { HANDWRITING_ICON_GROUPS, HANDWRITING_ICONS } from "../../../lib/handwritingIcons";
import { HANDWRITING_TOOL_BUTTONS } from "../constants";
import type { HandwritingToolbarProps } from "./toolbarTypes";
import {
  AnnotationToolbarShell,
  ToolbarColorPicker,
  ToolbarLayerControls,
  ToolbarLineStyleControls,
  ToolbarTextFormatControls,
  ToolbarToolButtons,
  ToolbarUndoRedo,
  ToolbarWidthControls,
  ToolbarTextBorderBgControls,
  ToolbarTableControls,
} from "./ToolbarShared";

/** 手写笔记工具栏（全工具 + 贴图 + 缩放） */
export default function HandwritingToolbar({
  tool,
  setTool,
  disabled,
  invalid,
  color,
  colorPickerRef,
  colorPickerOpen,
  setColorPickerOpen,
  handleColorChange,
  width,
  setWidth,
  handleWidthChange,
  lineStyle,
  setLineStyle,
  showWidth,
  showLineStyle,
  showTextFormat,
  showTextFormatForSelected,
  showLayerControls,
  textFontSize,
  handleTextFontSize,
  textBold,
  handleTextBold,
  fontBtnRef,
  fontPickerOpen,
  setFontPickerOpen,
  textFontFamily,
  bringToFront,
  sendToBack,
  undo,
  redo,
  undoCount,
  redoCount,
  zoomLevel,
  setZoomLevel,
  onInsertImage,
  onInsertIcon,
  pendingIconName,
  backgroundColor,
  handleBackgroundColorChange,
  backgroundStyle,
  handleBackgroundStyleChange,
  borderColor,
  handleBorderColorChange,
  borderStyle,
  handleBorderStyleChange,
  borderWidth,
  handleBorderWidthChange,
  isTableSelected,
  isShapeSelected,
  handleAddRow,
  handleRemoveRow,
  handleAddCol,
  handleRemoveCol,
}: HandwritingToolbarProps) {
  const [iconPickerOpen, setIconPickerOpen] = useState(false);
  const [iconQuery, setIconQuery] = useState("");
  const [iconGroup, setIconGroup] = useState<string | null>(null);
  const iconMatches = useMemo(() => {
    const query = iconQuery.trim().toLowerCase();
    return HANDWRITING_ICONS.filter((icon) => {
      const matchesGroup = !iconGroup || icon.group === iconGroup;
      const matchesQuery = !query || [icon.name, icon.group, ...icon.tags].join(" ").toLowerCase().includes(query);
      return matchesGroup && matchesQuery;
    });
  }, [iconGroup, iconQuery]);
  const showTextBgBorder =
    showTextFormat ||
    showTextFormatForSelected ||
    tool === "table" ||
    isTableSelected ||
    tool === "rectangle" ||
    tool === "ellipse" ||
    !!isShapeSelected;

  return (
    <AnnotationToolbarShell>
      <ToolbarToolButtons
        tools={HANDWRITING_TOOL_BUTTONS}
        tool={tool}
        setTool={setTool}
        disabled={disabled}
        invalid={invalid}
        trailing={
          <>
          <button
            type="button"
            className="annotation-icon-button"
            onClick={onInsertImage}
            disabled={disabled || invalid}
            title="插入图片"
          >
            <ImageIcon size={15} />
          </button>
          <div className="annotation-icon-picker-wrap">
            <button
              type="button"
              className={`annotation-icon-button ${iconPickerOpen ? "is-active" : ""}`}
              onClick={() => setIconPickerOpen((open) => !open)}
              disabled={disabled || invalid}
              title="插入 Tabler 图标"
            >
              <Shapes size={15} />
            </button>
            {iconPickerOpen && (
              <div className="annotation-icon-picker" role="dialog" aria-label="插入 Tabler 图标">
                <input
                  autoFocus
                  value={iconQuery}
                  onChange={(event) => setIconQuery(event.target.value)}
                  placeholder="搜索图标，例如 link、book"
                  className="annotation-icon-picker-search"
                />
                <div className="annotation-icon-picker-groups" role="tablist" aria-label="图标分类">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={!iconGroup}
                    className={!iconGroup ? "is-active" : ""}
                    onClick={() => setIconGroup(null)}
                  >
                    全部
                  </button>
                  {HANDWRITING_ICON_GROUPS.map((group) => (
                    <button
                      type="button"
                      key={group}
                      role="tab"
                      aria-selected={iconGroup === group}
                      className={iconGroup === group ? "is-active" : ""}
                      onClick={() => setIconGroup(group)}
                    >
                      {group}
                    </button>
                  ))}
                </div>
                <div className="annotation-icon-picker-grid">
                  {iconMatches.map((icon) => (
                    <button
                      type="button"
                      key={icon.name}
                      className="annotation-icon-picker-item"
                      title={`${icon.group} · ${icon.name}`}
                      onClick={() => {
                        onInsertIcon(icon.name);
                        setIconPickerOpen(false);
                        setIconQuery("");
                      }}
                    >
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <g dangerouslySetInnerHTML={{ __html: icon.svg }} />
                      </svg>
                    </button>
                  ))}
                  {iconMatches.length === 0 && <p className="annotation-icon-picker-empty">没有匹配的图标</p>}
                </div>
              </div>
            )}
          </div>
          </>
        }
      />
      {pendingIconName && (
        <span className="annotation-icon-placement-hint" title="按 Esc 取消">
          点击画布放置图标 · Esc 取消
        </span>
      )}
      <ToolbarColorPicker
        tool={tool}
        disabled={disabled}
        invalid={invalid}
        color={color}
        colorPickerRef={colorPickerRef}
        colorPickerOpen={colorPickerOpen}
        setColorPickerOpen={setColorPickerOpen}
        handleColorChange={handleColorChange}
      />
      <ToolbarWidthControls
        showWidth={showWidth}
        width={width}
        setWidth={setWidth}
        handleWidthChange={handleWidthChange}
        disabled={disabled}
        invalid={invalid}
      />
      <ToolbarLineStyleControls
        showLineStyle={showLineStyle}
        lineStyle={lineStyle}
        setLineStyle={setLineStyle}
        disabled={disabled}
        invalid={invalid}
      />
      <ToolbarTextFormatControls
        showTextFormat={!!(showTextFormat || tool === "table")}
        showTextFormatForSelected={!!(showTextFormatForSelected || isTableSelected)}
        textFontSize={textFontSize}
        handleTextFontSize={handleTextFontSize}
        textBold={textBold}
        handleTextBold={handleTextBold}
        fontBtnRef={fontBtnRef}
        fontPickerOpen={fontPickerOpen}
        setFontPickerOpen={setFontPickerOpen}
        textFontFamily={textFontFamily}
        disabled={disabled}
        invalid={invalid}
      />
      {showTextBgBorder && (
        <ToolbarTextBorderBgControls
          backgroundColor={backgroundColor}
          handleBackgroundColorChange={handleBackgroundColorChange}
          backgroundStyle={backgroundStyle}
          handleBackgroundStyleChange={handleBackgroundStyleChange}
          borderColor={borderColor}
          handleBorderColorChange={handleBorderColorChange}
          borderStyle={borderStyle}
          handleBorderStyleChange={handleBorderStyleChange}
          borderWidth={borderWidth}
          handleBorderWidthChange={handleBorderWidthChange}
          disabled={disabled}
          invalid={invalid}
        />
      )}
      <ToolbarTableControls
        isTableSelected={isTableSelected}
        handleAddRow={handleAddRow}
        handleRemoveRow={handleRemoveRow}
        handleAddCol={handleAddCol}
        handleRemoveCol={handleRemoveCol}
        disabled={disabled}
        invalid={invalid}
      />
      <ToolbarLayerControls
        showLayerControls={showLayerControls}
        bringToFront={bringToFront}
        sendToBack={sendToBack}
        disabled={disabled}
        invalid={invalid}
      />
      <ToolbarUndoRedo
        undo={undo}
        redo={redo}
        undoCount={undoCount}
        redoCount={redoCount}
        disabled={disabled}
        invalid={invalid}
      />
      <div className="annotation-toolbar-group annotation-zoom-group">
        <button
          type="button"
          className="annotation-icon-button"
          onClick={() => setZoomLevel((z) => Math.max(0.1, z - 0.25))}
          title="缩小"
        >
          <Minus size={13} />
        </button>
        <button
          type="button"
          className="annotation-zoom-label"
          onClick={() => setZoomLevel(1)}
          title="重置缩放"
        >
          {Math.round(zoomLevel * 100)}%
        </button>
        <button
          type="button"
          className="annotation-icon-button"
          onClick={() => setZoomLevel((z) => Math.min(4, z + 0.25))}
          title="放大"
        >
          <Plus size={13} />
        </button>
      </div>
    </AnnotationToolbarShell>
  );
}
