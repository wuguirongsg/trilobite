import { useEffect, useRef } from "react";
import type { Frame } from "../../lib/observation/source";

// Keep the last decoded image on screen until its replacement is ready.
export function ObservationPreview({ frame, label }: { frame: Frame; label: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    let cancelled = false;
    const image = new Image();
    image.src = frame.jpeg;
    void image.decode().then(() => {
      if (cancelled || !canvas.current) return;
      const target = canvas.current;
      const context = target.getContext("2d");
      if (!context) return;
      if (target.width !== image.naturalWidth || target.height !== image.naturalHeight) {
        target.width = image.naturalWidth;
        target.height = image.naturalHeight;
      }
      context.drawImage(image, 0, 0);
    }).catch(() => { /* Keep the previous frame on transient decode failure. */ });
    return () => { cancelled = true; };
  }, [frame.jpeg]);
  return <canvas ref={canvas} role="img" aria-label={label}
    className="absolute inset-0 h-full w-full object-contain" />;
}
