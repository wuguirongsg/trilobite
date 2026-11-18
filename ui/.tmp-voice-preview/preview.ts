import { paintGlassSheen, paintVoiceStatus, VOICE_INSET } from "../src/components/companion/companionVoiceScreen";

type Mode = "listening" | "thinking" | "speaking";

function drawEye(ctx: CanvasRenderingContext2D, cx: number, cy: number, tone: string): void {
  ctx.save();
  ctx.shadowColor = tone;
  ctx.shadowBlur = 26;
  ctx.fillStyle = tone;
  ctx.beginPath();
  ctx.ellipse(cx, cy, 28.8, 46.5, 0, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

function panel(mode: Mode, accent: string): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = 384;
  canvas.height = 276;
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = "#04090b";
  ctx.fillRect(0, 0, 384, 276);
  drawEye(ctx, 192 - 87, 134, "#BDE1FF");
  drawEye(ctx, 192 + 87, 134, "#BDE1FF");
  paintVoiceStatus(ctx, 384, mode, 1.2, 1, false, "#4DF0C4", accent, VOICE_INSET);
  paintGlassSheen(ctx, 384, 276);
  return canvas;
}

const host = document.getElementById("host")!;
for (const [mode, accent] of [["listening", "#FF4DF2"], ["thinking", "#FF4DF2"], ["speaking", "#FF4DF2"]] as [Mode, string][]) {
  const wrap = document.createElement("div");
  wrap.className = "cell";
  const label = document.createElement("div");
  label.textContent = mode;
  const canvas = panel(mode, accent);
  canvas.style.width = "576px";
  canvas.style.height = "414px";
  wrap.append(label, canvas);
  host.append(wrap);
}
