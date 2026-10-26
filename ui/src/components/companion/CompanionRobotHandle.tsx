import { getCurrentWindow } from "@tauri-apps/api/window";
import { useEffect, useRef, useState } from "react";

/**
 * 屏幕点击区（REQ-VOICE-FD-1 / REQ-VOICE-FD-2）。
 *
 * 语义变化：轻点不再是「展开伙伴工作台」，而是开始实时语音会话；
 * 打开工作台改由右键菜单承载，避免误触一次就把 176px 挂件撑成整窗。
 * 越过手抖阈值的位移仍然交给原生窗口拖动。
 */
export default function CompanionRobotHandle({
  state,
  onVoice,
  onExpand,
}: {
  state: string;
  onVoice: () => void;
  onExpand: () => void;
}) {
  const origin = useRef<{ id: number; x: number; y: number } | null>(null);
  const dragged = useRef(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!menuOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!wrapRef.current?.contains(event.target as Node)) setMenuOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [menuOpen]);

  return (
    <div ref={wrapRef} className="companion-robot__screen-wrap">
      <button
        type="button"
        className="companion-robot__screen"
        title={`${state} · 轻点开始语音对话，右键更多`}
        aria-label={`${state}，轻点开始实时语音对话；右键打开菜单；按住可拖动`}
        aria-haspopup="menu"
        aria-expanded={menuOpen}
        onPointerDown={(event) => {
          if (event.button !== 0 || !event.isPrimary) return;
          origin.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
          dragged.current = false;
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={(event) => {
          const start = origin.current;
          if (!start || start.id !== event.pointerId || !(event.buttons & 1)) return;
          if (Math.hypot(event.clientX - start.x, event.clientY - start.y) < 5) return;
          origin.current = null;
          dragged.current = true;
          event.currentTarget.releasePointerCapture(event.pointerId);
          void getCurrentWindow().startDragging().catch((error) => {
            console.warn("[companion] 拖动窗口失败", error);
          });
        }}
        onPointerUp={() => { origin.current = null; }}
        onPointerCancel={() => { origin.current = null; dragged.current = true; }}
        onLostPointerCapture={() => { origin.current = null; }}
        onContextMenu={(event) => {
          event.preventDefault();
          setMenuOpen(true);
        }}
        onKeyDown={(event) => {
          if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
            event.preventDefault();
            setMenuOpen(true);
          }
        }}
        onClick={(event) => {
          // 系统拖动可能吞掉 pointerup，也可能补发 click；只放行轻点或键盘激活。
          if (event.detail === 0 || !dragged.current) onVoice();
        }}
      >
        <span className="sr-only">轻点开始实时语音对话；右键打开菜单；按住可拖动</span>
      </button>

      {menuOpen && (
        <div role="menu" aria-label="伙伴智能体" className="companion-robot__menu">
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setMenuOpen(false);
              onExpand();
            }}
          >
            打开伙伴智能体
          </button>
        </div>
      )}
    </div>
  );
}
