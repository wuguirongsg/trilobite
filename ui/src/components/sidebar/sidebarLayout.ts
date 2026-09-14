export const SIDEBAR_WIDTH_KEY = "tlb-sidebar-width";
export const CHATS_RATIO_KEY = "tlb-sidebar-chats-ratio";
export const CHATS_COLLAPSED_KEY = "tlb-sidebar-chats-collapsed";
export const FILES_COLLAPSED_KEY = "tlb-sidebar-files-collapsed";

export const SIDEBAR_MIN_WIDTH = 200;
export const SIDEBAR_MAX_WIDTH = 480;
export const SIDEBAR_DEFAULT_WIDTH = 260;
export const CHATS_RATIO_DEFAULT = 0.42;
export const CHATS_RATIO_MIN = 0.18;
export const CHATS_RATIO_MAX = 0.82;
export const SECTION_HEADER_HEIGHT = 32;
export const SECTION_SPLITTER_HEIGHT = 6;

export function clampSidebarWidth(width: number): number {
  return Math.round(Math.max(SIDEBAR_MIN_WIDTH, Math.min(width, SIDEBAR_MAX_WIDTH)));
}

export function clampChatsRatio(ratio: number): number {
  if (!Number.isFinite(ratio)) return CHATS_RATIO_DEFAULT;
  return Math.min(CHATS_RATIO_MAX, Math.max(CHATS_RATIO_MIN, ratio));
}

export function readStoredNumber(key: string, fallback: number): number {
  try {
    const saved = localStorage.getItem(key);
    if (!saved) return fallback;
    const parsed = Number(saved);
    if (!Number.isFinite(parsed)) return fallback;
    return parsed;
  } catch {
    return fallback;
  }
}

export function readStoredBool(key: string, fallback: boolean): boolean {
  try {
    const saved = localStorage.getItem(key);
    if (saved === "1" || saved === "true") return true;
    if (saved === "0" || saved === "false") return false;
    return fallback;
  } catch {
    return fallback;
  }
}

export function persistNumber(key: string, value: number): void {
  try {
    localStorage.setItem(key, String(value));
  } catch {
    // ignore quota / private mode
  }
}

export function persistBool(key: string, value: boolean): void {
  try {
    localStorage.setItem(key, value ? "1" : "0");
  } catch {
    // ignore quota / private mode
  }
}

export function readSidebarWidth(): number {
  return clampSidebarWidth(readStoredNumber(SIDEBAR_WIDTH_KEY, SIDEBAR_DEFAULT_WIDTH));
}

export function readChatsRatio(): number {
  return clampChatsRatio(readStoredNumber(CHATS_RATIO_KEY, CHATS_RATIO_DEFAULT));
}

export const CHATS_PANE_MIN_HEIGHT = 128;
export const FILES_PANE_MIN_HEIGHT = 80;

/** Integer flex-grow so WKWebView does not collapse a fractional pane to 0. */
export function sectionFlexStyle(ratio: number, minHeight: number): {
  flexGrow: number;
  flexShrink: number;
  flexBasis: number;
  minHeight: number;
} {
  return {
    flexGrow: Math.max(1, Math.round(clampChatsRatio(ratio) * 100)),
    flexShrink: 1,
    flexBasis: 0,
    minHeight,
  };
}

/** Map a vertical pointer to the chats/files split ratio inside the explorer pane. */
export function chatsRatioFromPointer(
  clientY: number,
  containerTop: number,
  containerHeight: number,
  headerHeight = SECTION_HEADER_HEIGHT,
  splitterHeight = SECTION_SPLITTER_HEIGHT,
): number {
  const available = containerHeight - headerHeight * 2 - splitterHeight;
  if (available <= 0) return CHATS_RATIO_DEFAULT;
  const chatsBody = clientY - containerTop - headerHeight;
  return clampChatsRatio(chatsBody / available);
}
