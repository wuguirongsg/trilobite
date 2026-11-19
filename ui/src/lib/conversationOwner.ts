/**
 * 会话域判定：主窗口与独立伙伴窗口运行在不同 WebView，由入口决定 Host namespace。
 *
 * 放在 lib 而不是组件层，是因为调用方已经不止一个：会话索引（convStorage）、
 * 动作处理器（appActions）与编辑器服务（agentEditor）都要用。lib 不能反向依赖
 * components，否则多出来的调用方只能各复制一份路径判断——判错域就意味着读写
 * 另一个 namespace 的会话，这是最难排查的一类串号。
 */

export type ConversationOwner = "main_agent" | "companion";

export function conversationOwner(): ConversationOwner {
  return window.location.pathname.endsWith("/companion.html")
    || window.location.pathname === "/companion.html"
    ? "companion"
    : "main_agent";
}
