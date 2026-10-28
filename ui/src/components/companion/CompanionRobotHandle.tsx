import { useEffect, useRef, useState } from "react";
import { LONG_PRESS_MS, resolveSwipe, swipeThreshold, type SwipeDirection } from "./companionScreen";

/**
 * 屏幕手势层（REQ-157）。
 *
 * 屏幕只有 70×49 逻辑 px、物理 18.4×13.1mm，约等于一个指腹：所以整块屏就是
 * 唯一的命中区，靠上下滑动翻页来扩展，而不是在屏上堆多个可点目标。
 *
 * 手势分工：
 * - 轻点        → 表情态开始实时语音；菜单态执行当前页
 * - 上下滑动    → 表情态进菜单；菜单态翻一页
 * - 长按 ≥500ms → 打开完整伙伴工作台
 * - 右键        → 进菜单（鼠标用户的兜底入口，不必先猜手势）
 *
 * 不再在屏内调 startDragging：移窗交给 `.companion-robot__drag` 外壳层，
 * 屏内拖动全部让给翻页，否则「想翻页却把窗口拖走」是必现的误操作。
 */
export default function CompanionRobotHandle({
  state,
  menuOpen,
  pageLabel,
  pageIndex,
  pageCount,
  onActivate,
  onSwipe,
  onExpand,
  onOpenMenu,
  onPressedChange,
}: {
  state: string;
  menuOpen: boolean;
  pageLabel: string;
  pageIndex: number;
  pageCount: number;
  onActivate: () => void;
  onSwipe: (direction: SwipeDirection) => void;
  /** 长按或键盘菜单触发，落到完整工作台。 */
  onExpand: () => void;
  onOpenMenu: () => void;
  onPressedChange: (pressed: boolean) => void;
}) {
  const origin = useRef<{ id: number; x: number; y: number } | null>(null);
  const swiped = useRef(false);
  const longPressed = useRef(false);
  const longPressTimer = useRef<number | null>(null);
  /** 屏幕菜单画在纹理里，屏幕阅读器读不到：键盘触发时另给一份 DOM 菜单。 */
  const [keyboardMenuOpen, setKeyboardMenuOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);

  const clearLongPress = () => {
    if (longPressTimer.current !== null) {
      window.clearTimeout(longPressTimer.current);
      longPressTimer.current = null;
    }
  };

  useEffect(() => () => {
    if (longPressTimer.current !== null) window.clearTimeout(longPressTimer.current);
  }, []);

  useEffect(() => {
    if (!keyboardMenuOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!wrapRef.current?.contains(event.target as Node)) setKeyboardMenuOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setKeyboardMenuOpen(false);
    };
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [keyboardMenuOpen]);

  const label = menuOpen ? `菜单第 ${pageIndex + 1}/${pageCount} 页 ${pageLabel}` : state;
  const action = menuOpen ? "执行当前项" : "开始实时语音对话";
  const gesture = menuOpen ? "翻页" : "打开菜单";

  return (
    <div ref={wrapRef} className="companion-robot__screen-wrap">
      <button
        type="button"
        className="companion-robot__screen"
        data-menu-open={menuOpen ? "true" : "false"}
        data-page-index={pageIndex}
        title={`${label} · 轻点${action}，上下滑动${gesture}，长按打开工作台，右键更多`}
        aria-label={`${label}；轻点${action}；上下滑动${gesture}；长按打开伙伴工作台；右键打开菜单`}
        aria-haspopup="menu"
        aria-expanded={keyboardMenuOpen || menuOpen}
        onPointerDown={(event) => {
          if (event.button !== 0 || !event.isPrimary) return;
          origin.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
          swiped.current = false;
          longPressed.current = false;
          onPressedChange(true);
          event.currentTarget.setPointerCapture(event.pointerId);
          clearLongPress();
          longPressTimer.current = window.setTimeout(() => {
            longPressed.current = true;
            onExpand();
          }, LONG_PRESS_MS);
        }}
        onPointerMove={(event) => {
          const start = origin.current;
          if (!start || start.id !== event.pointerId || !(event.buttons & 1)) return;
          // 阈值跟着屏幕高度走：窗口能缩放到 1/2～2 倍，固定像素在大尺寸下会过于敏感。
          const direction = resolveSwipe(
            event.clientX - start.x,
            event.clientY - start.y,
            swipeThreshold(event.currentTarget.clientHeight),
          );
          if (direction === "none") return;
          // 一次按下只翻一页：屏高 49px，连续滑动很容易一滑翻掉好几页。
          origin.current = null;
          swiped.current = true;
          clearLongPress();
          onSwipe(direction);
        }}
        onPointerUp={() => {
          clearLongPress();
          onPressedChange(false);
          origin.current = null;
        }}
        onPointerCancel={() => {
          clearLongPress();
          onPressedChange(false);
          origin.current = null;
          swiped.current = true;
        }}
        onLostPointerCapture={() => {
          clearLongPress();
          onPressedChange(false);
          origin.current = null;
        }}
        onContextMenu={(event) => {
          event.preventDefault();
          onOpenMenu();
        }}
        onKeyDown={(event) => {
          if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
            event.preventDefault();
            setKeyboardMenuOpen(true);
          }
        }}
        onClick={(event) => {
          // 键盘激活的 detail 为 0；指针激活要排除已经翻页或长按的那一次点击。
          if (event.detail === 0 || !(swiped.current || longPressed.current)) onActivate();
        }}
      >
        <span className="sr-only">
          {menuOpen ? `菜单第 ${pageIndex + 1} 页：${pageLabel}` : "轻点开始实时语音对话"}；
          上下滑动{gesture}；长按打开工作台；右键打开菜单
        </span>
      </button>

      {keyboardMenuOpen && (
        <div role="menu" aria-label="伙伴智能体" className="companion-robot__menu">
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setKeyboardMenuOpen(false);
              onOpenMenu();
            }}
          >
            屏幕菜单
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setKeyboardMenuOpen(false);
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
