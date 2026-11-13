import { useEffect, useRef, useState } from "react";
import {
  LONG_PRESS_MS,
  WHEEL_TURN_MS,
  accumulateWheel,
  dragThreshold,
  type SwipeDirection,
} from "./companionScreen";
import { useT } from "../../i18n";

/**
 * 屏幕手势层（REQ-157 / REQ-199）。
 *
 * 屏幕只有 70×49 逻辑 px、物理 18.4×13.1mm，约等于一个指腹：所以整块屏就是
 * 唯一的命中区，靠鼠标滚轮翻页来扩展，而不是在屏上堆多个可点目标。
 *
 * 手势分工：
 * - 轻点          → 表情态开始实时语音；菜单态执行当前页
 * - 拖动（>3px）  → 移动窗口（交给系统拖拽，跟手且不丢后续鼠标事件）
 * - 滚轮          → 表情态进菜单；菜单态翻一页
 * - 长按 ≥500ms   → 打开完整伙伴工作台
 * - 右键          → 进菜单（鼠标用户的兜底入口，不必先猜手势）
 *
 * 屏幕内的滑动不再翻页（REQ-199）：同一根轴既拖窗又翻页必然互相抢手势，
 * 真机上就是「想翻页却把窗口拖走」。翻页改到滚轮，屏幕整块留给拖窗。
 */

/**
 * 让系统接管窗口拖动。动态 import 是为了 jsdom/浏览器预览下也不炸；
 * 写法与标题栏的 AppTitleBar.withCurrentWindow 一致。
 */
async function startWindowDrag() {
  try {
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    await getCurrentWindow().startDragging();
  } catch (error) {
    console.warn("Companion window drag failed", error);
  }
}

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
  /** 滚轮翻页：调用方沿用原来的菜单状态机（进菜单、翻页、第一页退出）。 */
  onSwipe: (direction: SwipeDirection) => void;
  /** 长按或键盘菜单触发，落到完整工作台。 */
  onExpand: () => void;
  onOpenMenu: () => void;
  onPressedChange: (pressed: boolean) => void;
}) {
  const t = useT();
  const origin = useRef<{ id: number; x: number; y: number } | null>(null);
  /** 这一次按下已经被拖动/长按/取消占用：尾随的 click 不再算轻点。 */
  const gestureUsed = useRef(false);
  const longPressTimer = useRef<number | null>(null);
  /** 滚轮累积量：触控板一次轻扫会连发几十个像素级事件，够一档才翻一页。 */
  const wheelCarried = useRef(0);
  const lastWheelTurn = useRef(0);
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

  const label = menuOpen
    ? t("companion.handle.menu_page_title", { page: pageIndex + 1, count: pageCount, label: pageLabel })
    : state;
  const action = menuOpen ? t("companion.handle.action_execute") : t("companion.handle.action_start_voice");
  const gesture = menuOpen ? t("companion.handle.gesture_flip") : t("companion.handle.gesture_open_menu");

  return (
    <div ref={wrapRef} className="companion-robot__screen-wrap">
      <button
        type="button"
        className="companion-robot__screen"
        data-menu-open={menuOpen ? "true" : "false"}
        data-page-index={pageIndex}
        title={t("companion.handle.title", { label, action, gesture })}
        aria-label={t("companion.handle.aria", { label, action, gesture })}
        aria-haspopup="menu"
        aria-expanded={keyboardMenuOpen || menuOpen}
        onPointerDown={(event) => {
          if (event.button !== 0 || !event.isPrimary) return;
          origin.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
          gestureUsed.current = false;
          onPressedChange(true);
          event.currentTarget.setPointerCapture(event.pointerId);
          clearLongPress();
          longPressTimer.current = window.setTimeout(() => {
            gestureUsed.current = true;
            onExpand();
          }, LONG_PRESS_MS);
        }}
        onPointerMove={(event) => {
          const start = origin.current;
          if (!start || start.id !== event.pointerId || !(event.buttons & 1)) return;
          // 阈值跟着屏幕高度走：窗口能缩放到 1/2～2 倍，固定像素在大尺寸下会过于敏感。
          const travel = Math.hypot(event.clientX - start.x, event.clientY - start.y);
          if (travel < dragThreshold(event.currentTarget.clientHeight)) return;
          // 越过阈值就归拖窗：一次按下只发起一次，后续鼠标事件交给系统。
          origin.current = null;
          gestureUsed.current = true;
          clearLongPress();
          onPressedChange(false);
          const target = event.currentTarget;
          // 系统接管拖拽前先放掉指针捕获；jsdom 没有 hasPointerCapture，故按能力判断。
          if (typeof target.hasPointerCapture === "function" && target.hasPointerCapture(event.pointerId)) {
            target.releasePointerCapture(event.pointerId);
          }
          void startWindowDrag();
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
          gestureUsed.current = true;
        }}
        onLostPointerCapture={() => {
          clearLongPress();
          onPressedChange(false);
          origin.current = null;
        }}
        onWheel={(event) => {
          const { carried, direction } = accumulateWheel(wheelCarried.current, event.deltaY);
          wheelCarried.current = carried;
          if (direction === "none") return;
          // 节流放在累积之后：被吞掉的那一档不留到下一次，惯性连滚不会攒着一起翻。
          const now = performance.now();
          if (now - lastWheelTurn.current < WHEEL_TURN_MS) return;
          lastWheelTurn.current = now;
          onSwipe(direction);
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
          const used = gestureUsed.current;
          gestureUsed.current = false;
          // 键盘激活的 detail 为 0，且不会有 pointerdown 污染手势标记。
          if (event.detail === 0 || !used) onActivate();
        }}
      >
        <span className="sr-only">
          {t("companion.handle.screen_hint", {
            state: menuOpen
              ? t("companion.handle.menu_page_screen", { page: pageIndex + 1, label: pageLabel })
              : t("companion.handle.action_start_voice"),
            gesture,
          })}
        </span>
      </button>

      {keyboardMenuOpen && (
        <div role="menu" aria-label={t("companion.handle.menu_label")} className="companion-robot__menu">
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setKeyboardMenuOpen(false);
              onOpenMenu();
            }}
          >
            {t("companion.handle.menu_screen")}
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setKeyboardMenuOpen(false);
              onExpand();
            }}
          >
            {t("companion.handle.menu_open")}
          </button>
        </div>
      )}
    </div>
  );
}
