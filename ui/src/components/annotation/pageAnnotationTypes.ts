import type { AnnotationLayerProps } from "./types";

/** 文字笔记页面批注 Host / Editor 共用 props（固定 mode=page） */
export type PageAnnotationHostProps = Omit<AnnotationLayerProps, "mode">;

export type PageAnnotationViewerProps = {
  document: NonNullable<AnnotationLayerProps["document"]>;
  noteId: string;
};
