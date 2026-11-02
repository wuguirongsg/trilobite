import { X } from "lucide-react";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

interface ImageLightboxProps {
  src: string;
  alt?: string;
  title?: string;
  onClose: () => void;
}

/**
 * 图片全屏预览层（对话里粘贴的图片、Markdown 正文图片共用）。
 *
 * 刻意不复用 DiagramLightbox：后者按内容 offsetWidth 计算 fit，图片未加载完成时
 * 尺寸为 0 会让内容以 opacity:0 常驻不可见。这里只做 contain 铺满 + 双击 1:1。
 */
export function ImageLightbox({ src, alt = "", title, onClose }: ImageLightboxProps) {
  const [actualSize, setActualSize] = useState(false);

  useEffect(() => {
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  const label = title || alt || "图片";

  const content = (
    <div
      className="fixed inset-0 z-[200] flex flex-col"
      style={{ background: "rgba(0,0,0,0.92)" }}
      role="dialog"
      aria-modal="true"
      aria-label={`${label} 预览`}
      onClick={onClose}
    >
      <div className="flex h-12 shrink-0 items-center gap-2 border-b border-white/10 px-4">
        <span className="truncate select-none text-xs text-white/60">{label}</span>
        <span className="ml-auto hidden select-none text-[11px] text-white/25 sm:block">
          双击切换 1:1 · Esc 关闭
        </span>
        <button
          type="button"
          onClick={onClose}
          className="ml-2 flex h-7 w-7 items-center justify-center rounded-md text-white/60 hover:bg-white/10 hover:text-white"
          aria-label="关闭预览"
        >
          <X size={14} />
        </button>
      </div>

      <div
        className={`flex min-h-0 flex-1 items-center justify-center p-6 ${
          actualSize ? "overflow-auto" : "overflow-hidden"
        }`}
      >
        <img
          src={src}
          alt={alt}
          onDoubleClick={() => setActualSize((prev) => !prev)}
          onClick={(event) => event.stopPropagation()}
          className={
            actualSize
              ? "max-h-none max-w-none cursor-zoom-out select-none"
              : "max-h-full max-w-full cursor-zoom-in object-contain select-none"
          }
          title={actualSize ? "双击缩回适应屏幕" : "双击查看原始尺寸"}
        />
      </div>
    </div>
  );

  // renderToStaticMarkup（node 环境单测）不支持 portal，此时直接内联渲染
  if (typeof document === "undefined") return content;
  return createPortal(content, document.body);
}
