import React, { Component, type ReactNode } from "react";

interface BoundaryProps {
  children: ReactNode;
  blockType: string;
  raw?: string;
}

interface BoundaryState {
  error: Error | null;
  showRaw: boolean;
}

export class BlockErrorBoundary extends Component<BoundaryProps, BoundaryState> {
  state: BoundaryState = { error: null, showRaw: false };

  static getDerivedStateFromError(error: Error): Pick<BoundaryState, "error"> {
    return { error };
  }

  render() {
    if (!this.state.error) return this.props.children;
    const { blockType, raw } = this.props;
    const { error, showRaw } = this.state;
    return (
      <div className="my-1 overflow-hidden rounded-lg border border-error/30 bg-error/5">
        <div className="flex items-center gap-2 border-b border-error/20 bg-error/10 px-3 py-1.5">
          <span className="select-none font-mono text-[11px] text-error/80">{blockType}</span>
          <span className="text-[11px] text-error/60">· block 渲染失败</span>
          {raw && (
            <button
              type="button"
              className="ml-auto text-[10px] text-on-surface-variant hover:text-on-surface"
              onClick={() => this.setState((s) => ({ showRaw: !s.showRaw }))}
            >
              {showRaw ? "收起" : "查看原始内容"}
            </button>
          )}
        </div>
        <div className="px-3 py-2 font-mono text-[11px] text-error/70">{error.message}</div>
        {showRaw && raw && (
          <pre className="max-h-48 overflow-auto whitespace-pre-wrap border-t border-error/20 px-3 py-2 font-mono text-[11px] text-on-surface-variant">
            {raw}
          </pre>
        )}
      </div>
    );
  }
}

interface EditorBoundaryProps {
  children: ReactNode;
  body: string;
  onReload: () => void;
}

/** L3：包裹 BlockNoteView，编辑器崩溃时显示原始 markdown + 重新加载按钮，不影响侧边栏和标题栏。 */
export class NoteEditorBoundary extends Component<
  EditorBoundaryProps,
  { error: Error | null; componentStack: string; showDetails: boolean }
> {
  state = { error: null as Error | null, componentStack: "", showDetails: false };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, errorInfo: { componentStack?: string | null }) {
    // 生产包不会自动打印 componentStack，这里显式记录方便定位具体是哪个 block 触发崩溃
    console.error("NoteEditorBoundary caught error:", error, errorInfo.componentStack);
    this.setState({ componentStack: errorInfo.componentStack ?? "" });
  }

  render() {
    if (!this.state.error) return this.props.children;
    const { body, onReload } = this.props;
    const { error, componentStack, showDetails } = this.state;
    const details = [error.stack, componentStack].filter(Boolean).join("\n\n");
    return (
      <div className="flex h-full flex-col gap-4 overflow-auto p-8 font-sans">
        <div className="flex items-center gap-3">
          <span className="text-sm font-medium text-error">编辑器内容渲染失败</span>
          <span className="truncate font-mono text-xs text-on-surface-variant/60">
            {error.message}
          </span>
          {details && (
            <button
              type="button"
              onClick={() => this.setState((s) => ({ showDetails: !s.showDetails }))}
              className="shrink-0 text-xs text-on-surface-variant hover:text-on-surface"
            >
              {showDetails ? "收起详情" : "查看详情"}
            </button>
          )}
          <button
            type="button"
            onClick={() => { this.setState({ error: null }); onReload(); }}
            className="ml-auto shrink-0 rounded border border-primary/40 px-3 py-1 text-sm text-primary hover:bg-primary/5"
          >
            重新加载此笔记
          </button>
        </div>
        {showDetails && details && (
          <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-lg border border-error/20 bg-error/5 p-4 font-mono text-xs leading-relaxed text-error/80">
            {details}
          </pre>
        )}
        <pre className="flex-1 overflow-auto whitespace-pre-wrap rounded-lg border border-outline-variant/20 bg-surface-container/30 p-4 font-mono text-xs leading-relaxed text-on-surface-variant/80">
          {body || "（无内容）"}
        </pre>
      </div>
    );
  }
}

/**
 * 将 block render 函数包进 BlockErrorBoundary，捕获同步 React 渲染异常。
 * 异步 render 错误（如 mermaid/D2 编译）仍由各 block 内部的 .catch() 处理。
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function withBlockError<P extends Record<string, any>>(
  BlockComponent: (props: P) => ReactNode,
  blockType: string,
  getRaw?: (props: P) => string | undefined,
): (props: P) => React.ReactElement {
  const SafeComponent = BlockComponent as React.FC<P>;
  return (props: P) => (
    <BlockErrorBoundary blockType={blockType} raw={getRaw?.(props)}>
      <SafeComponent {...props} />
    </BlockErrorBoundary>
  );
}
