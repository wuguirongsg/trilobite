/**
 * 屏幕上的语音三态图形（REQ-159）。
 *
 * 与 CompanionRobot 拆开：这里只依赖 canvas 2d 与纯函数相位，
 * 既能被独立渲染成图核对小屏可读性，也不必把 3D 场景拖进任何验证里。
 */
import { easeOutCubic } from "./companionScreen";
import type { VoiceToolProgress } from "../../lib/voice/dialogue";
import {
  VOICE_BAR_COUNT, ecgOffset, listenRing, speakRing, voiceBarHeight, type VoiceScreenMode,
} from "./companionVoiceGlyph";

/** 三态图形与眼睛同一水平线：切换时屏幕的重心不会跳。 */
export const VOICE_MID_Y = 134;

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

/** 聆听：麦克风轮廓。屏上只占约 20 px 高，所以只留胶囊 + 拾音弧 + 支杆三笔。 */
function paintMicGlyph(ctx: CanvasRenderingContext2D, scale: number, tone: string): void {
  ctx.save();
  ctx.scale(scale, scale);
  ctx.strokeStyle = tone;
  ctx.lineWidth = 12;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.shadowColor = tone;
  ctx.shadowBlur = 8;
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
function paintThoughtWave(ctx: CanvasRenderingContext2D, elapsed: number, tone: string): void {
  const halfWidth = 118;
  // 振幅吃满屏高的一半：80px 宽的屏上细线会被看成一根折线，撑开才读得出「心跳」。
  const amplitude = 50;
  const period = 150;
  // 相位整体随时间推进，波形就向左走：新的一拍从右侧出现。
  const drift = elapsed * 96;
  ctx.save();
  ctx.strokeStyle = tone;
  ctx.lineWidth = 15;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.shadowColor = tone;
  ctx.shadowBlur = 6;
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
function paintSpeakingBars(ctx: CanvasRenderingContext2D, elapsed: number, accent: string): void {
  const minHeight = 20;
  const maxHeight = 92;
  const barWidth = 13;
  const gap = 27;
  ctx.save();
  ctx.fillStyle = accent;
  ctx.shadowColor = accent;
  ctx.shadowBlur = 10;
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
 * 语音三态整屏图形：聆听 = 麦克风 + 由外向内收的环，
 * 思考 = 心电图，播报 = 跳动竖条 + 由内向外扩散的弧。
 *
 * 这三态是这块屏当下唯一要说的内容，所以绘制层直接替代表情与跑马灯：
 * 语义上「机器人在听/在想/在说」优先于情绪表情；退出语音即回到表情。
 */
export function paintVoiceStatus(
  ctx: CanvasRenderingContext2D, width: number, mode: Exclude<VoiceScreenMode, "idle">,
  elapsed: number, age: number, reducedMotion: boolean, tone: string, accent: string,
): void {
  // 表情→图形不硬切：0.28s 淡入 + 轻微放大，读起来是「屏幕换了内容」。
  const enter = reducedMotion ? 1 : easeOutCubic(Math.min(1, Math.max(0, age) / 0.28));
  ctx.save();
  ctx.globalAlpha = enter;
  ctx.translate(width / 2, VOICE_MID_Y + 6);
  const scale = 0.88 + 0.12 * enter;
  ctx.scale(scale, scale);

  if (mode === "listening") {
    if (!reducedMotion) {
      ctx.lineWidth = 8;
      ctx.strokeStyle = tone;
      for (const index of [0, 1]) {
        const ring = listenRing(elapsed, index, 122, 42);
        ctx.globalAlpha = enter * ring.alpha;
        ctx.beginPath();
        ctx.arc(0, 0, ring.radius, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.globalAlpha = enter;
    }
    // 麦克风轻微呼吸：静止的图标分不清「在听」和「已暂停」。
    paintMicGlyph(ctx, reducedMotion ? 1 : 1 + Math.sin(elapsed * 2.4) * 0.04, tone);
    ctx.restore();
    return;
  }

  if (mode === "thinking") {
    paintThoughtWave(ctx, elapsed, tone);
    ctx.restore();
    return;
  }

  paintSpeakingBars(ctx, elapsed, accent);
  if (!reducedMotion) {
    // 外扩弧是「声音在扩散」的唯一线索，小屏上很容易被压没：线更粗、起点更靠内。
    ctx.lineWidth = 10;
    ctx.strokeStyle = accent;
    for (const index of [0, 1]) {
      const ring = speakRing(elapsed, index, 64, 112);
      ctx.globalAlpha = enter * ring.alpha;
      ctx.beginPath();
      ctx.arc(0, 0, ring.radius, 0, Math.PI * 2);
      ctx.stroke();
    }
  }
  ctx.restore();
}
