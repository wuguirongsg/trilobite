import { Suspense, lazy } from "react";
import type { CodeEditorCoreProps, CodeEditorLanguage } from "./CodeEditorCore";

export type { CodeEditorLanguage };

const CodeEditorCore = lazy(() =>
  import("./CodeEditorCore").then((m) => ({ default: m.CodeEditorCore })),
);

function Fallback({ minHeight }: { minHeight?: string }) {
  return (
    <div
      className="w-full animate-pulse bg-surface-container/30 font-mono text-[13px]"
      style={{ minHeight: minHeight ?? "200px" }}
    />
  );
}

export function CodeEditor(props: CodeEditorCoreProps) {
  return (
    <Suspense fallback={<Fallback minHeight={props.minHeight} />}>
      <CodeEditorCore {...props} />
    </Suspense>
  );
}
