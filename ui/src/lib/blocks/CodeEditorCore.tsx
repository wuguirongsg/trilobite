import ReactCodeMirror, { type Extension } from "@uiw/react-codemirror";
import { oneDark } from "@codemirror/theme-one-dark";
import { EditorView, keymap } from "@codemirror/view";
import { Prec } from "@codemirror/state";
import { mermaid } from "codemirror-lang-mermaid";
import { markdown } from "@codemirror/lang-markdown";
import { useMemo } from "react";

export type CodeEditorLanguage = "mermaid" | "d2" | "latex";

const LANG_EXTS: Record<CodeEditorLanguage, () => Extension[]> = {
  mermaid: () => [mermaid()],
  d2: () => [],
  latex: () => [markdown()],
};

// 长行自动折行（公式/标签不会跑出屏幕外）
const lineWrapping = EditorView.lineWrapping;

// 让编辑器背景透明，和父容器融合
const transparentBg = EditorView.theme({
  "&": { background: "transparent !important" },
  ".cm-scroller": { background: "transparent !important" },
  ".cm-gutters": { background: "transparent !important", borderRight: "1px solid rgba(128,128,128,0.15)" },
  ".cm-content": { fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace", fontSize: "13px" },
  ".cm-line": { padding: "0 4px 0 0" },
  "&.cm-focused": { outline: "none" },
});

export interface CodeEditorCoreProps {
  value: string;
  onChange: (val: string) => void;
  onBlur?: () => void;
  onEscape?: () => void;
  language: CodeEditorLanguage;
  placeholder?: string;
  minHeight?: string;
  dark: boolean;
  autoFocus?: boolean;
}

export function CodeEditorCore({
  value,
  onChange,
  onBlur,
  onEscape,
  language,
  placeholder,
  minHeight = "200px",
  dark,
  autoFocus,
}: CodeEditorCoreProps) {
  const escExt = useMemo<Extension[]>(
    () =>
      onEscape
        ? [Prec.highest(keymap.of([{ key: "Escape", run: () => { onEscape(); return true; } }]))]
        : [],
    [onEscape],
  );

  const langExt = useMemo(() => LANG_EXTS[language](), [language]);

  return (
    <ReactCodeMirror
      value={value}
      onChange={onChange}
      onBlur={onBlur}
      theme={dark ? oneDark : "light"}
      extensions={[transparentBg, lineWrapping, ...langExt, ...escExt]}
      minHeight={minHeight}
      placeholder={placeholder}
      autoFocus={autoFocus}
      basicSetup={{
        lineNumbers: true,
        foldGutter: false,
        dropCursor: false,
        allowMultipleSelections: true,
        indentOnInput: true,
        bracketMatching: true,
        closeBrackets: true,
        autocompletion: false,
        highlightActiveLine: true,
        highlightSelectionMatches: true,
        tabSize: 2,
      }}
    />
  );
}
