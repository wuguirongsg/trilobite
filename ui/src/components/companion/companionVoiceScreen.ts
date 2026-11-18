/**
 * 屏幕上的语音三态图形（REQ-159）。
 *
 * 与 CompanionRobot 拆开：这里只依赖 canvas 2d 与纯函数相位，
 * 既能被独立渲染成图核对小屏可读性，也不必把 3D 场景拖进任何验证里。
 *
 * 2026-11 调整：三态不再整屏替掉表情，而是缩到两只眼睛中间（paintVoiceStatus 的 inset），
 * 眼神和「在听 / 在想 / 在说」同时可读。深度方向是「在玻璃后方」而不是「凹进屏幕」：
 * 靠大范围体积光（光在玻璃里散射）+ 图形略小略虚 + 一层压在图形之上的玻璃反光，
 * 读成悬浮在屏幕内侧的全息投影。因此不做任何接触阴影——有投影就变成内凹了。
 */
import { easeOutCubic } from "./companionScreen";
import type { VoiceToolProgress } from "../../lib/voice/dialogue";
import {
  VOICE_BAR_COUNT, ecgOffset, listenRing, speakRing, voiceBarHeight, type VoiceScreenMode,
} from "./companionVoiceGlyph";

/** 三态图形与眼睛同一水平线：切换时屏幕的重心不会跳。 */
export const VOICE_MID_Y = 134;

/** 投影位置与尺寸（纹理 px，屏为 384×276）；不是凹槽，只是「这块玻璃内部」的一块区域。 */
export interface VoiceInset {
  cx: number;
  cy: number;
  width: number;
  height: number;
  /** 图形相对整屏尺寸的缩放；线宽不跟着缩，见 paintVoiceGlyph 的 weight。 */
  scale: number;
}

/**
 * 默认位置：屏幕右上角，像状态栏图标那样不抢表情的位。
 *
 * 边界是算过的：屏圆角半径约 51px，右上角 (363, 22) 距离圆心 (333, 51) 约 43px，落在圆角内；
 * 离右边缘 21px、离顶边 22px。右眼顶部在 y≈87.5，118×72、scale 0.4 的麦克风本体只到 y≈80，
 * 所以本体不会被右眼挡住，只有体积光晕与外扩环会被压住——层级仍是「投影在眼睛后面」。
 */
export const VOICE_INSET: VoiceInset = { cx: 304, cy: 58, width: 118, height: 72, scale: 0.4 };

/** 悬浮在玻璃后方：略小、略虚、略暗，三个量一起才读得出「离屏幕有一段距离」。 */
const GLASS_SCALE = 0.94;
const GLASS_BLUR = 1.4;
const GLASS_ALPHA = 0.86;
/** 后方的光没有贴面那么锐：发光收一半。 */
const GLASS_GLOW = 0.5;

/** 色调是 #rrggbb，这里只用来拼 rgba 字符串。 */
function rgbOf(hex: string): string {
  const value = hex.replace("#", "");
  const full = value.length === 3 ? value.split("").map((c) => c + c).join("") : value;
  const n = Number.parseInt(full.slice(0, 6), 16);
  if (!Number.isFinite(n)) return "140, 240, 210";
  return `${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}`;
}

/** A real tool stage, not an estimated completion bar, on the existing display. */
export function paintToolProgress(ctx: CanvasRenderingContext2D, width: number, progress: VoiceToolProgress,
  elapsed: number, english: boolean, tone: string): void {
  ctx.save();
  ctx.textAlign = "center";
  ctx.fillStyle = "#d3f4eb";
  ctx.font = '500 26px system-ui, sans-serif';
  const waiting = progress.tool === "wait_for_user_response" && progress.remaining_ms !== undefined;
  ctx.fillText(waiting ? (english ? "Your turn" : "轮到你了") : `${english ? "Step" : "步骤"} ${progress.step}`, width / 2, 68);
  let size = 44;
  do { ctx.font = `600 ${size}px system-ui, sans-serif`; size -= 2; }
  while (ctx.measureText(progress.label).width > width - 52 && size >= 26);
  ctx.fillStyle = tone;
  ctx.fillText(progress.label, width / 2, 139, width - 52);
  ctx.font = '500 26px system-ui, sans-serif';
  ctx.fillStyle = "#d3f4eb";
  const seconds = Math.max(0, Math.floor(elapsed));
  const state = waiting ? (progress.receiving ? (english ? "Listening to you" : "正在听你说")
    : (english ? `${Math.ceil(progress.remaining_ms! / 1000)}s to reply` : `还等 ${Math.ceil(progress.remaining_ms! / 1000)} 秒`))
    : progress.status === "failed" ? (english ? "Step failed" : "本步失败")
    : progress.status === "completed" ? (english ? "Step completed" : "本步完成")
      : english ? `${seconds}s elapsed` : `已用 ${seconds} 秒`;
  ctx.fillText(state, width / 2, 211, width - 52);
  ctx.restore();
}

/**
 * 玻璃后方的体积光：光从图形往外散，被玻璃吸收，所以范围大、亮度低、没有锐边，
 * 越往外越淡。这一层是「在屏幕后方」最主要的线索——贴在表面的贴图不会有这么一片散射。
 */
function paintHologramHalo(ctx: CanvasRenderingContext2D, inset: VoiceInset, tone: string): void {
  const rgb = rgbOf(tone);
  // 半径略小于图形包围盒：多出来的部分会被眼睛盖住，正是「在后面」的证据。
  const radius = Math.max(inset.width, inset.height) * 0.85;
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  const halo = ctx.createRadialGradient(inset.cx, inset.cy, 2, inset.cx, inset.cy, radius);
  halo.addColorStop(0, `rgba(${rgb}, 0.16)`);
  halo.addColorStop(0.36, `rgba(${rgb}, 0.07)`);
  halo.addColorStop(0.72, `rgba(${rgb}, 0.018)`);
  halo.addColorStop(1, `rgba(${rgb}, 0)`);
  ctx.fillStyle = halo;
  ctx.fillRect(inset.cx - radius, inset.cy - radius, radius * 2, radius * 2);
  ctx.restore();
}

/** 全息闪烁：亮度轻微起伏，才像投出来的光；贴纸不会闪。 */
function hologramFlicker(elapsed: number, reducedMotion: boolean): number {
  if (reducedMotion) return 1;
  return 0.93 + 0.07 * (Math.sin(elapsed * 7.3) + Math.sin(elapsed * 17.9)) * 0.5;
}

/**
 * 全息扫描线：横向暗条。屏幕底色本来就接近纯黑，所以暗条落在底色上等于隐形，
 * 只在发光的图形上切出条纹——这正是投影该有的样子，也是「不是贴纸」最直接的信号。
 */
function paintHologramScan(ctx: CanvasRenderingContext2D, inset: VoiceInset, reducedMotion: boolean): void {
  if (reducedMotion) return;
  const left = inset.cx - inset.width / 2;
  const top = inset.cy - inset.height / 2;
  ctx.save();
  ctx.fillStyle = "rgba(0, 0, 0, 0.36)";
  for (let y = top; y < top + inset.height; y += 5) {
    ctx.fillRect(left, y, inset.width, 1.6);
  }
  ctx.restore();
}

/**
 * 屏幕玻璃表面：一道斜向反光带 + 顶部边缘亮线 + 很轻的四角压暗。
 *
 * 关键在这层压在图形**之上**——内容被玻璃的反光盖住一角，才读成「在玻璃后面」。
 * 只给语音态用：表情本来就该贴着玻璃发亮，整屏压一层会把它闷掉。
 */
export function paintGlassSheen(ctx: CanvasRenderingContext2D, width: number, height: number): void {
  ctx.save();
  // 反射要能被看见才叫玻璃：原来 5.5% 铺在近黑屏上等于没有。
  const sheen = ctx.createLinearGradient(0, 0, width * 0.78, height * 0.92);
  sheen.addColorStop(0, "rgba(255, 255, 255, 0.115)");
  sheen.addColorStop(0.16, "rgba(255, 255, 255, 0.038)");
  sheen.addColorStop(0.33, "rgba(255, 255, 255, 0)");
  sheen.addColorStop(0.68, "rgba(210, 255, 250, 0.02)");
  sheen.addColorStop(1, "rgba(150, 220, 240, 0.032)");
  ctx.fillStyle = sheen;
  ctx.fillRect(0, 0, width, height);

  // 顶部边缘的一道细高光：玻璃有厚度，上沿会先接到光。
  const edge = ctx.createLinearGradient(0, 0, 0, height * 0.11);
  edge.addColorStop(0, "rgba(226, 255, 250, 0.075)");
  edge.addColorStop(1, "rgba(226, 255, 250, 0)");
  ctx.fillStyle = edge;
  ctx.fillRect(0, 0, width, height * 0.11);

  const vignette = ctx.createRadialGradient(width / 2, height / 2, height * 0.3,
    width / 2, height / 2, height * 0.95);
  vignette.addColorStop(0, "rgba(0, 0, 0, 0)");
  vignette.addColorStop(1, "rgba(0, 0, 0, 0.2)");
  ctx.fillStyle = vignette;
  ctx.fillRect(0, 0, width, height);
  ctx.restore();
}

/** 聆听：麦克风轮廓。屏上只占约 20 px 高，所以只留胶囊 + 拾音弧 + 支杆三笔。 */
function paintMicGlyph(ctx: CanvasRenderingContext2D, scale: number, tone: string,
  weight = 1, blur = 1): void {
  ctx.save();
  ctx.scale(scale, scale);
  ctx.strokeStyle = tone;
  // 线宽按 weight 放大，抵消外层 CTM 的缩小：图标变小，但笔画在屏上粗细不变。
  ctx.lineWidth = 12 * weight;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.shadowColor = tone;
  ctx.shadowBlur = 8 * blur;
  // 麦头：竖圆角胶囊
  ctx.beginPath();
  ctx.roundRect(-20, -62, 40, 76, 20);
  ctx.stroke();
  // 拾音弧：下半圈，包住麦头
  ctx.beginPath();
  ctx.arc(0, 2, 33, Math.PI * 0.18, Math.PI * 0.82);
  ctx.stroke();
  // 支杆与底座
  ctx.beginPath();
  ctx.moveTo(0, 35);
  ctx.lineTo(0, 52);
  ctx.moveTo(-17, 54);
  ctx.lineTo(17, 54);
  ctx.stroke();
  ctx.restore();
}

/** 思考：一条心电图自右向左流过屏（监护仪的扫法），不是原地上下抖。 */
function paintThoughtWave(ctx: CanvasRenderingContext2D, elapsed: number, tone: string,
  weight = 1, blur = 1): void {
  const halfWidth = 118;
  // 振幅吃满屏高的一半：80px 宽的屏上细线会被看成一根折线，撑开才读得出「心跳」。
  const amplitude = 50;
  const period = 150;
  // 相位整体随时间推进，波形就向左走：新的一拍从右侧出现。
  const drift = elapsed * 96;
  ctx.save();
  ctx.strokeStyle = tone;
  ctx.lineWidth = 15 * weight;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.shadowColor = tone;
  ctx.shadowBlur = 6 * blur;
  ctx.beginPath();
  for (let x = -halfWidth; x <= halfWidth; x += 3) {
    // 波形的负值代表向上：主尖峰（-1）画在基线之上，与监护仪一致。
    const y = ecgOffset((x + drift) / period) * amplitude;
    if (x === -halfWidth) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
  ctx.restore();
}

/** 播报：跳动的音量竖条——「这句话正在往外走」。 */
function paintSpeakingBars(ctx: CanvasRenderingContext2D, elapsed: number, accent: string, blur = 1): void {
  const minHeight = 20;
  const maxHeight = 92;
  const barWidth = 13;
  const gap = 27;
  ctx.save();
  ctx.fillStyle = accent;
  ctx.shadowColor = accent;
  ctx.shadowBlur = 10 * blur;
  for (let index = 0; index < VOICE_BAR_COUNT; index += 1) {
    const height = voiceBarHeight(index, elapsed, minHeight, maxHeight);
    const x = (index - (VOICE_BAR_COUNT - 1) / 2) * gap - barWidth / 2;
    ctx.beginPath();
    ctx.roundRect(x, -height / 2, barWidth, height, barWidth / 2);
    ctx.fill();
  }
  ctx.restore();
}

/**
 * 三态本体（不含定位与淡入）：由 paintVoiceStatus 决定画在整屏正中还是凹槽里。
 * weight 抵消外层缩放保线宽，blur 单独收发光——洞里的图形不该像贴在玻璃上那样亮。
 */
function paintVoiceGlyph(
  ctx: CanvasRenderingContext2D, mode: Exclude<VoiceScreenMode, "idle">,
  elapsed: number, reducedMotion: boolean, tone: string, accent: string,
  weight: number, blur: number,
): void {
  if (mode === "listening") {
    if (!reducedMotion) {
      ctx.lineWidth = 8 * weight;
      ctx.strokeStyle = tone;
      for (const index of [0, 1]) {
        const ring = listenRing(elapsed, index, 122, 42);
        const alpha = ctx.globalAlpha;
        ctx.globalAlpha = alpha * ring.alpha;
        ctx.beginPath();
        ctx.arc(0, 0, ring.radius, 0, Math.PI * 2);
        ctx.stroke();
        ctx.globalAlpha = alpha;
      }
    }
    // 麦克风轻微呼吸：静止的图标分不清「在听」和「已暂停」。
    paintMicGlyph(ctx, reducedMotion ? 1 : 1 + Math.sin(elapsed * 2.4) * 0.04, tone, weight, blur);
    return;
  }

  if (mode === "thinking") {
    paintThoughtWave(ctx, elapsed, tone, weight, blur);
    return;
  }

  paintSpeakingBars(ctx, elapsed, accent, blur);
  if (!reducedMotion) {
    // 外扩弧是「声音在扩散」的唯一线索，小屏上很容易被压没：线更粗、起点更靠内。
    ctx.lineWidth = 10 * weight;
    ctx.strokeStyle = accent;
    for (const index of [0, 1]) {
      const ring = speakRing(elapsed, index, 64, 112);
      const alpha = ctx.globalAlpha;
      ctx.globalAlpha = alpha * ring.alpha;
      ctx.beginPath();
      ctx.arc(0, 0, ring.radius, 0, Math.PI * 2);
      ctx.stroke();
      ctx.globalAlpha = alpha;
    }
  }
}

/**
 * 语音三态图形：聆听 = 麦克风 + 由外向内收的环，思考 = 心电图，播报 = 跳动竖条 + 外扩弧。
 *
 * 不传 inset 时铺满整屏（工具步骤等需要整屏的场合）；传 inset 时先铺一层体积光，
 * 再把该位置上的图形缩小、压暗、轻微虚化——离玻璃越远的光越散、越弱、越不锐。
 */
export function paintVoiceStatus(
  ctx: CanvasRenderingContext2D, width: number, mode: Exclude<VoiceScreenMode, "idle">,
  elapsed: number, age: number, reducedMotion: boolean, tone: string, accent: string,
  inset?: VoiceInset,
): void {
  // 表情→图形不硬切：0.28s 淡入 + 轻微放大，读起来是「屏幕换了内容」。
  const enter = reducedMotion ? 1 : easeOutCubic(Math.min(1, Math.max(0, age) / 0.28));

  if (inset) {
    paintHologramHalo(ctx, inset, tone);
    const base = inset.scale * GLASS_SCALE;
    const flicker = hologramFlicker(elapsed, reducedMotion);

    // 体积扩散层：同一图形放大一圈、糊较狠、压得很淡，垫在核心层后面。
    // 单线条发光只会读成「亮线」，有这一层才有「光在玻璃里散开的体积」。
    ctx.save();
    ctx.globalAlpha = enter * GLASS_ALPHA * 0.42 * flicker;
    ctx.translate(inset.cx, inset.cy);
    ctx.scale(base * 1.1, base * 1.1);
    ctx.filter = "blur(7px)";
    paintVoiceGlyph(ctx, mode, elapsed, reducedMotion, tone, accent, 1 / base, 0.2);
    ctx.restore();

    // 核心层：淡入时轻微放大，读起来是从玻璃深处浮上来，而不是贴上去。
    ctx.save();
    ctx.globalAlpha = enter * GLASS_ALPHA * flicker;
    ctx.translate(inset.cx, inset.cy);
    const scale = base * (0.96 + 0.04 * enter);
    ctx.scale(scale, scale);
    ctx.filter = `blur(${GLASS_BLUR}px)`;
    paintVoiceGlyph(ctx, mode, elapsed, reducedMotion, tone, accent, 1 / base, GLASS_GLOW);
    ctx.restore();

    paintHologramScan(ctx, inset, reducedMotion);
    return;
  }

  ctx.save();
  ctx.globalAlpha = enter;
  ctx.translate(width / 2, VOICE_MID_Y + 6);
  const scale = 0.88 + 0.12 * enter;
  ctx.scale(scale, scale);
  paintVoiceGlyph(ctx, mode, elapsed, reducedMotion, tone, accent, 1 / scale, 1);
  ctx.restore();
}
