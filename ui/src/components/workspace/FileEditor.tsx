import Editor from "@monaco-editor/react";
import { useEffect } from "react";
import "../../lib/monacoEnv";
import { monacoLanguage } from "../../lib/fileKind";
import { useFileStore } from "../../stores/fileStore";
import { useThemeStore } from "../../stores/themeStore";
import { resolveMonacoTheme, useEditorPrefsStore } from "../../stores/editorPrefsStore";

export function FileEditor() {
  const { current, draft, setDraft, save } = useFileStore();
  const resolved = useThemeStore((s) => s.resolved);
  const prefs = useEditorPrefsStore();
  const monacoTheme = resolveMonacoTheme(prefs.theme, resolved);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "s") {
        e.preventDefault();
        void save();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [save]);

  if (!current || current.kind !== "text") return null;

  return (
    <Editor
      height="100%"
      language={monacoLanguage(current.relativePath)}
      value={draft}
      theme={monacoTheme}
      onChange={(value) => setDraft(value ?? "")}
      options={{
        minimap: { enabled: prefs.minimap },
        fontSize: prefs.fontSize,
        fontFamily: prefs.fontFamily,
        lineNumbers: prefs.lineNumbers ? "on" : "off",
        wordWrap: prefs.wordWrap ? "on" : "off",
        scrollBeyondLastLine: false,
        automaticLayout: true,
        padding: { top: 12, bottom: 12 },
      }}
    />
  );
}
