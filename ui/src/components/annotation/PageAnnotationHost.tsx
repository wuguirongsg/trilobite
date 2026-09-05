import { lazy, Suspense } from "react";
import type { PageAnnotationHostProps } from "./pageAnnotationTypes";

const PageAnnotationViewer = lazy(() => import("./PageAnnotationViewer"));
const PageAnnotationEditor = lazy(() => import("./PageAnnotationEditor"));

/** 预加载页面批注编辑模块（可在「添加批注」hover 时调用） */
export function prefetchPageAnnotationEditor() {
  void import("./PageAnnotationEditor");
}

/** 文字笔记页面批注入口：只读 Viewer / 编辑 Editor 按需 lazy 加载 */
export default function PageAnnotationHost({
  active,
  visible,
  document,
  ...rest
}: PageAnnotationHostProps) {
  if (!document && !active) return null;

  if (active) {
    return (
      <Suspense fallback={null}>
        <PageAnnotationEditor active={active} visible={visible} document={document} {...rest} />
      </Suspense>
    );
  }

  if (document && visible) {
    return (
      <Suspense fallback={null}>
        <PageAnnotationViewer document={document} noteId={rest.noteId} />
      </Suspense>
    );
  }

  return null;
}
