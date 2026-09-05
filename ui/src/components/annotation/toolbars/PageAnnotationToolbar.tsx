import { Eye, EyeOff, Trash2, X } from "lucide-react";
import { PAGE_TOOL_BUTTONS } from "../constants";
import type { PageAnnotationToolbarProps } from "./toolbarTypes";
import {
  AnnotationToolbarShell,
  ToolbarColorPicker,
  ToolbarLayerControls,
  ToolbarLineStyleControls,
  ToolbarTextFormatControls,
  ToolbarToolButtons,
  ToolbarUndoRedo,
  ToolbarWidthControls,
} from "./ToolbarShared";

/** 文字笔记页面批注工具栏（含便利贴，不含手写文字/贴图） */
export default function PageAnnotationToolbar({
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
  hasStrokes,
  setClearConfirmOpen,
  onVisibleChange,
  visible,
  setDraftStroke,
  onActiveChange,
}: PageAnnotationToolbarProps) {
  return (
    <AnnotationToolbarShell>
      <ToolbarToolButtons
        tools={PAGE_TOOL_BUTTONS}
        tool={tool}
        setTool={setTool}
        disabled={disabled}
        invalid={invalid}
      />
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
        showTextFormat={showTextFormat}
        showTextFormatForSelected={showTextFormatForSelected}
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
        trailing={
          <>
            <button
              type="button"
              className="annotation-icon-button"
              onClick={() => setClearConfirmOpen(true)}
              disabled={!hasStrokes || disabled || invalid}
              title="清空批注"
            >
              <Trash2 size={15} />
            </button>
            <button
              type="button"
              className="annotation-icon-button"
              onClick={() => onVisibleChange(!visible)}
              disabled={!hasStrokes}
              title={visible ? "隐藏批注" : "显示批注"}
            >
              {visible ? <Eye size={15} /> : <EyeOff size={15} />}
            </button>
            <button
              type="button"
              className="annotation-icon-button"
              onClick={(event) => {
                event.preventDefault();
                event.stopPropagation();
                setDraftStroke(null);
                onActiveChange(false);
              }}
              title="退出批注"
            >
              <X size={15} />
            </button>
          </>
        }
      />
    </AnnotationToolbarShell>
  );
}
