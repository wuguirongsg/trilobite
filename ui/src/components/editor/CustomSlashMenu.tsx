import { useEffect, useRef, useState } from "react";
import { SuggestionMenuProps } from "@blocknote/react";
import { formatShortcutBadges } from "./slashShortcuts";

interface CustomSlashMenuProps extends SuggestionMenuProps<any> {
  onClose?: () => void;
}

export function CustomSlashMenu({
  items,
  selectedIndex,
  onItemClick,
}: CustomSlashMenuProps) {
  const [focusedPanel, setFocusedPanel] = useState<"main" | "sub">("main");
  const [subSelectedIndex, setSubSelectedIndex] = useState<number>(0);
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null);
  const [subMenuTop, setSubMenuTop] = useState<number>(0);

  const containerRef = useRef<HTMLDivElement>(null);

  const activeIndex = hoveredIndex !== null ? hoveredIndex : selectedIndex;
  const activeItem = items[activeIndex ?? -1];
  const hasSubMenu = activeItem?.isSubMenuTrigger && activeItem.subMenuItems && activeItem.subMenuItems.length > 0;

  // Track subMenu vertical position alignment with the active main menu item
  useEffect(() => {
    if (activeIndex === null || activeIndex === undefined || activeIndex === -1 || !containerRef.current) return;
    const itemsEl = containerRef.current.querySelectorAll(".slash-menu-item");
    const activeEl = itemsEl[activeIndex] as HTMLElement;
    if (activeEl) {
      setSubMenuTop(activeEl.offsetTop - containerRef.current.scrollTop);
    }
  }, [activeIndex, items]);

  const handleScroll = (e: React.UIEvent<HTMLDivElement>) => {
    const container = e.currentTarget;
    const itemsEl = container.querySelectorAll(".slash-menu-item");
    const activeIdx = hoveredIndex !== null ? hoveredIndex : selectedIndex;
    if (activeIdx !== null && activeIdx !== undefined && activeIdx !== -1) {
      const activeEl = itemsEl[activeIdx] as HTMLElement;
      if (activeEl) {
        setSubMenuTop(activeEl.offsetTop - container.scrollTop);
      }
    }
  };

  // Keydown interceptor in capture phase to handle keyboard navigation between panels
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const currentActiveItem = items[selectedIndex ?? -1];
      const hasSub = currentActiveItem?.isSubMenuTrigger && currentActiveItem.subMenuItems && currentActiveItem.subMenuItems.length > 0;

      if (focusedPanel === "main") {
        if (e.key === "ArrowRight" || e.key === "Enter") {
          if (hasSub) {
            e.preventDefault();
            e.stopPropagation();
            setFocusedPanel("sub");
            setSubSelectedIndex(0);
          }
        }
      } else if (focusedPanel === "sub") {
        const subItems = currentActiveItem.subMenuItems;
        if (e.key === "ArrowLeft") {
          e.preventDefault();
          e.stopPropagation();
          setFocusedPanel("main");
        } else if (e.key === "ArrowDown") {
          e.preventDefault();
          e.stopPropagation();
          setSubSelectedIndex(prev => (prev + 1) % subItems.length);
        } else if (e.key === "ArrowUp") {
          e.preventDefault();
          e.stopPropagation();
          setSubSelectedIndex(prev => (prev - 1 + subItems.length) % subItems.length);
        } else if (e.key === "Enter") {
          e.preventDefault();
          e.stopPropagation();
          const targetSubItem = subItems[subSelectedIndex];
          if (targetSubItem) {
            onItemClick?.(targetSubItem);
          }
        }
      }
    };

    window.addEventListener("keydown", handleKeyDown, true);
    return () => {
      window.removeEventListener("keydown", handleKeyDown, true);
    };
  }, [items, selectedIndex, focusedPanel, subSelectedIndex, onItemClick]);

  if (items.length === 0) {
    return (
      <div className="select-none overflow-y-auto w-[320px] rounded-xl border border-[var(--inknode-hairline)] bg-[var(--inknode-surface-card)] p-3 text-center text-xs text-[var(--inknode-muted)] shadow-2xl z-50">
        无匹配项目
      </div>
    );
  }

  let lastGroup = "";

  const handleMouseLeaveContainer = () => {
    setHoveredIndex(null);
    setFocusedPanel("main");
  };

  return (
    <div 
      className="relative flex items-start"
      onMouseLeave={handleMouseLeaveContainer}
    >
      {/* Main Menu List */}
      <div 
        ref={containerRef}
        className="custom-slash-menu select-none overflow-y-auto max-h-[360px] w-[320px] rounded-xl border border-[var(--inknode-hairline)] bg-[var(--inknode-surface-card)] p-2 shadow-2xl z-50 focus:outline-none scrollbar-thin"
        tabIndex={0}
        onScroll={handleScroll}
        onMouseDown={(e) => {
          // Prevent editor from losing focus when clicking items
          e.preventDefault();
        }}
      >
        {items.map((item, index) => {
          const isSelected = index === selectedIndex && focusedPanel === "main";
          // Also highlight trigger as active if focused on its sub panel
          const isTriggerActive = index === selectedIndex && focusedPanel === "sub";
          const showHeader = item.group && item.group !== lastGroup;
          if (showHeader) {
            lastGroup = item.group!;
          }

          const hint = item.hint || item.subtext;
          const badge =
            !item.isSubMenuTrigger
              ? formatShortcutBadges(item.shortcuts)
              : null;

          return (
            <div key={`${item.title}-${index}`}>
              {showHeader && (
                <div className="px-3 py-1.5 text-[10px] font-bold uppercase tracking-wider text-[var(--inknode-muted)]/75 mt-2 first:mt-0 select-none">
                  {item.group}
                </div>
              )}
              <div
                className={`slash-menu-item flex items-center gap-3 px-3 py-2 rounded-lg cursor-pointer transition-all duration-150 relative ${
                  isSelected
                    ? "bg-[var(--inknode-surface-soft)] border-l-4 border-[var(--inknode-coral)] pl-2"
                    : isTriggerActive
                      ? "bg-[var(--inknode-surface-soft)]/75 pl-2"
                      : "hover:bg-[var(--inknode-surface-soft)]/50"
                }`}
                onMouseEnter={() => {
                  setHoveredIndex(index);
                  if (focusedPanel === "sub" && index !== selectedIndex) {
                    setFocusedPanel("main");
                  }
                }}
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  if (item.isSubMenuTrigger) {
                    setFocusedPanel("sub");
                    setSubSelectedIndex(0);
                  } else {
                    onItemClick?.(item);
                  }
                }}
              >
                {item.icon && (
                  <div className={`w-8 h-8 flex items-center justify-center rounded-md text-base transition-colors ${
                    isSelected || isTriggerActive
                      ? "bg-[var(--inknode-surface-card)] text-[var(--inknode-coral)]" 
                      : "bg-[var(--inknode-surface-soft)] text-[var(--inknode-muted)]"
                  }`}>
                    {item.icon}
                  </div>
                )}
                <div className="flex-1 min-w-0">
                  <div className="text-sm font-medium text-[var(--inknode-ink)] truncate">
                    {item.title}
                  </div>
                  {hint && (
                    <div className="text-xs text-[var(--inknode-muted)] truncate mt-0.5">
                      {hint}
                    </div>
                  )}
                </div>
                {badge && (
                  <kbd
                    className={`shrink-0 max-w-[7.5rem] truncate rounded px-1.5 py-0.5 text-[10px] font-mono tracking-tight border ${
                      isSelected || isTriggerActive
                        ? "border-[var(--inknode-hairline)] bg-[var(--inknode-surface-card)] text-[var(--inknode-ink)]/80"
                        : "border-transparent bg-[var(--inknode-surface-soft)] text-[var(--inknode-muted)]"
                    }`}
                  >
                    {badge}
                  </kbd>
                )}
                {item.isSubMenuTrigger && (
                  <div className="text-xs text-[var(--inknode-muted)] select-none pr-1">
                    ▶
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Flyout Sub-menu List */}
      {hasSubMenu && (
        <div 
          className="absolute left-[100%] overflow-y-auto max-h-[360px] w-[260px] rounded-xl border border-[var(--inknode-hairline)] bg-[var(--inknode-surface-card)] p-2 shadow-2xl z-50 scrollbar-thin animate-in fade-in slide-in-from-left-2 duration-150"
          style={{ top: `${subMenuTop}px` }}
          onMouseEnter={() => {
            setFocusedPanel("sub");
            if (hoveredIndex === null && selectedIndex !== undefined) {
              setHoveredIndex(selectedIndex);
            }
          }}
          onMouseDown={(e) => {
            e.preventDefault(); // Prevent editor focus loss
          }}
        >
          {activeItem.subMenuItems.map((subItem: any, subIndex: number) => {
            const isSubSelected = focusedPanel === "sub" && subIndex === subSelectedIndex;
            const hint = subItem.hint || subItem.subtext;
            const badge = formatShortcutBadges(subItem.shortcuts);
            return (
              <div
                key={`${subItem.title}-${subIndex}`}
                className={`flex items-center gap-3 px-3 py-2 rounded-lg cursor-pointer transition-all duration-150 ${
                  isSubSelected
                    ? "bg-[var(--inknode-surface-soft)] border-l-4 border-[var(--inknode-coral)] pl-2"
                    : "hover:bg-[var(--inknode-surface-soft)]/50"
                }`}
                onMouseEnter={() => {
                  setSubSelectedIndex(subIndex);
                }}
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  onItemClick?.(subItem);
                }}
              >
                {subItem.icon && (
                  <div className={`w-8 h-8 flex items-center justify-center rounded-md text-base transition-colors ${
                    isSubSelected 
                      ? "bg-[var(--inknode-surface-card)] text-[var(--inknode-coral)]" 
                      : "bg-[var(--inknode-surface-soft)] text-[var(--inknode-muted)]"
                  }`}>
                    {subItem.icon}
                  </div>
                )}
                <div className="flex-1 min-w-0">
                  <div className="text-sm font-medium text-[var(--inknode-ink)] truncate">
                    {subItem.title}
                  </div>
                  {hint && (
                    <div className="text-xs text-[var(--inknode-muted)] truncate mt-0.5">
                      {hint}
                    </div>
                  )}
                </div>
                {badge && (
                  <kbd
                    className={`shrink-0 max-w-[7.5rem] truncate rounded px-1.5 py-0.5 text-[10px] font-mono tracking-tight border ${
                      isSubSelected
                        ? "border-[var(--inknode-hairline)] bg-[var(--inknode-surface-card)] text-[var(--inknode-ink)]/80"
                        : "border-transparent bg-[var(--inknode-surface-soft)] text-[var(--inknode-muted)]"
                    }`}
                  >
                    {badge}
                  </kbd>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
