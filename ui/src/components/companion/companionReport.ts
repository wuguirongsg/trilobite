/** Decode historical A messages whose final control envelope was stored as prose. */
export function companionReportText(content: string): string {
  const text = content.trim();
  const end = text;
  for (let start = 0; start < end.length; start += 1) {
    if (end[start] !== "{") continue;
    let depth = 0;
    let quoted = false;
    let escaped = false;
    let finish = start;
    for (; finish < end.length; finish += 1) {
      const char = end[finish];
      if (quoted) {
        if (escaped) escaped = false;
        else if (char === "\\") escaped = true;
        else if (char === '"') quoted = false;
      } else if (char === '"') quoted = true;
      else if (char === "{") depth += 1;
      else if (char === "}" && --depth === 0) { finish += 1; break; }
    }
    const rawPrefix = end.slice(0, start).trim();
    const fenced = /```(?:json)?\s*$/.test(rawPrefix);
    let suffix = end.slice(finish).trim();
    if (fenced && suffix.startsWith("```")) suffix = suffix.slice(3).trim();
    if (suffix && !/^执行记录 [\w-]+（最近 /u.test(suffix)) continue;
    try {
      const report: unknown = JSON.parse(end.slice(start, finish));
      if (!report || typeof report !== "object") continue;
      const { kind, message } = report as { kind?: unknown; message?: unknown };
      if (!["progress", "question", "result"].includes(String(kind)) || typeof message !== "string" || !message.trim()) continue;
      const prefix = rawPrefix.replace(/```(?:json)?\s*$/, "").trim();
      return [prefix, message.trim(), suffix].filter(Boolean).join("\n\n");
    } catch { /* Ordinary prose and code remain unchanged. */ }
  }
  return content;
}
