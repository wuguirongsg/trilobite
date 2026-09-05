import AnnotationLayer from "../AnnotationLayer";
import type { PageAnnotationHostProps } from "./pageAnnotationTypes";

/** 文字笔记页面批注编辑层（lazy chunk，包装完整 AnnotationLayer） */
export default function PageAnnotationEditor(props: PageAnnotationHostProps) {
  return <AnnotationLayer mode="page" {...props} />;
}
