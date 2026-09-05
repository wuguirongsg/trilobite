import { convertFileSrc } from "@tauri-apps/api/core";
import { marked } from "marked";
import { useEffect, useMemo, useState } from "react";
import { api } from "../../lib/tauri";
import { AnimatedEllipsis } from "./AnimatedEllipsis";


// ── marked 配置 ────────────────────────────────────────────────
marked.setOptions({ breaks: true });

// ── 模块级 vault path 缓存（只 IPC 一次）────────────────────────
let _cachedVaultPath = "";
let _vaultPathPromise: Promise<string> | null = null;

function getVaultPath(): Promise<string> {
  if (_cachedVaultPath) return Promise.resolve(_cachedVaultPath);
  if (_vaultPathPromise) return _vaultPathPromise;
  _vaultPathPromise = api
    .getActiveVault()
    .then((v) => {
      _cachedVaultPath = v.path;
      return v.path;
    })
    .catch(() => "");
  return _vaultPathPromise;
}

// ── Markdown 渲染组件 ─────────────────────────────────────────

/** 将 HTML 字符串里所有 <img src="..."> 的相对/绝对本地路径替换为 asset:// 协议 URL。
 * vault 内的相对路径（如 ../../.inknote/assets/xxx.png）无法被 WebView 直接渲染。
 */
function resolveImageSrcs(html: string, vaultPath: string): string {
  // 快速路径：无图片时跳过解析
  if (!html.includes("<img")) return html;
  return html.replace(
    /(<img[^>]+src=")([^"]+)(")/gi,
    (_, prefix, src, suffix) => {
      // 已经是 tauri/asset/data/blob 协议的直接跳过
      if (/^(asset|tauri|data|blob|https?):/.test(src)) return _;
      try {
        let absPath: string;
        if (src.startsWith("/")) {
          absPath = src;
        } else {
          // 相对路径：相对于 vault 根目录解析，去掉 ../../ 前缀后拼接
          const base = vaultPath.endsWith("/") ? vaultPath : vaultPath + "/";
          const normalized = src.replace(/^(\.\.\/)+/, "");
          absPath = base + normalized;
        }
        return prefix + convertFileSrc(absPath) + suffix;
      } catch {
        return _;
      }
    }
  );
}

export function MarkdownContent({ content, streaming }: { content: string; streaming?: boolean }) {
  const [vaultPath, setVaultPath] = useState(_cachedVaultPath);

  useEffect(() => {
    if (!_cachedVaultPath) {
      void getVaultPath().then((p) => { if (p) setVaultPath(p); });
    }
  }, []);

  const html = useMemo(() => {
    if (!content) return "";
    try {
      const raw = marked.parse(content) as string;
      return vaultPath ? resolveImageSrcs(raw, vaultPath) : raw;
    } catch {
      return content;
    }
  }, [content, vaultPath]);


  if (!content && !streaming) return null;

  return (
    <div className="relative">
      {html ? (
        <div
          className="history-rendered agent-md text-sm"
          dangerouslySetInnerHTML={{ __html: html }}
        />
      ) : (
        <AnimatedEllipsis />
      )}
      {streaming && content && (
        <span className="inline-block w-0.5 h-3.5 bg-current ml-0.5 align-text-bottom animate-pulse" />
      )}
    </div>
  );
}
