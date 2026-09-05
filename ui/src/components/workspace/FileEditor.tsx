import Editor from "@monaco-editor/react";
import { useEffect } from "react";
import "../../lib/monacoEnv";
import { monacoLanguage } from "../../lib/fileKind";
import { useFileStore } from "../../stores/fileStore";
import { useThemeStore } from "../../stores/themeStore";

export function FileEditor() {
  const { current, draft, setDraft, save } = useFileStore();
  const resolved = useThemeStore((s) => s.resolved);
  const monacoTheme = resolved === "dark" ? "vs-dark" : "light";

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
        minimap: { enabled: false },
        fontSize: 13,
        wordWrap: "on",
        scrollBeyondLastLine: false,
        automaticLayout: true,
      }}
    />
  );
}
