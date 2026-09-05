import { useEffect, useRef, useState } from "react";

/**
 * 监听元素是否进入视口，进入后永远返回 true（不随滚动离开而重置）。
 * 用于延迟渲染视口外的重型内容（图表、公式等）。
 */
export function useInViewport(rootMargin = "200px 0px") {
  const ref = useRef<HTMLDivElement>(null);
  const [inViewport, setInViewport] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el || inViewport) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setInViewport(true);
          observer.disconnect();
        }
      },
      { rootMargin },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [inViewport, rootMargin]);

  return { ref, inViewport };
}
