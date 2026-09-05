import AnnotationLayer from "../AnnotationLayer";
import type { AnnotationLayerProps } from "./types";

export type HandwritingLayerProps = Omit<AnnotationLayerProps, "mode">;

/** 手写笔记批注画布（lazy chunk） */
export default function HandwritingLayer(props: HandwritingLayerProps) {
  return <AnnotationLayer mode="handwriting" {...props} />;
}
