import ReadOnlyAnnotationSvg from "./ReadOnlyAnnotationSvg";
import type { PageAnnotationViewerProps } from "./pageAnnotationTypes";
import { useAnnotationImageCache } from "./useAnnotationImageCache";
import { usePageAnnotationScale } from "./usePageAnnotationScale";

/** 文字笔记页面批注只读 overlay（lazy chunk） */
export default function PageAnnotationViewer({ document, noteId }: PageAnnotationViewerProps) {
  const { hostRef, scale } = usePageAnnotationScale(document);
  const imageUrlCache = useAnnotationImageCache(document, noteId);

  if (!document.strokes.length) return null;

  return (
    <div
      ref={hostRef}
      className="annotation-host absolute inset-0 z-20"
      style={{ pointerEvents: "none" }}
    >
      <ReadOnlyAnnotationSvg document={document} imageUrlCache={imageUrlCache} scale={scale} />
    </div>
  );
}
