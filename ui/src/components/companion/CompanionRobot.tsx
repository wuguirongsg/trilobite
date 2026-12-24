import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { convertFileSrc } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { useCallback, useEffect, useMemo, useRef, useState, type MutableRefObject } from "react";
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import CompanionRobotLimbs from "./CompanionRobotLimbs";
import { getCompanionDesire, type CompanionDesire } from "./companionMessagesClient";
import { describeRobotMood, type RobotEmotion, type RobotMood } from "./companionStatusText";
import {
  buildScreenPages, clampPage, clearMediaOffPage, easeOutCubic, markMediaEnded, MENU_SWIPE_MS, stepMenu,
  toggleScreenMedia,
  type ScreenMedia, type ScreenTransition, type SwipeDirection,
} from "./companionScreen";
import CompanionRobotHandle from "./CompanionRobotHandle";
import { isVoiceInteractionActive, selectEyeExpression, type EyeExpression } from "./companionEyeExpression";
import { createIdleExpressionPlayer } from "./companionIdleExpression";
import { createBodyMotionPlayer, restingBodyPose } from "./companionBodyMotion";
import {
  applyEmotionEvent, decayEmotion, emotionIntensity, fromServerEmotion, neutralEmotion,
  type EmotionEvent, type EmotionState,
} from "./companionEmotion";
import { voiceScreenMode, type VoiceScreenMode } from "./companionVoiceGlyph";
import { paintGlassSheen, paintToolProgress, paintVoiceStatus, VOICE_INSET } from "./companionVoiceScreen";
import type { VoiceEmotionState, VoiceToolProgress } from "../../lib/voice/dialogue";
import { voiceStateMeta, type VoiceSessionState } from "./voiceSession";
import { useT } from "../../i18n";
import "./companionRobot.css";
// 屏内影片的播放器实体样式（REQ-158）单独放：它不属于 3D 机身，只是纹理的帧源。
import "./companionMedia.css";

/**
 * 桌面小机器人（REQ-152）。
 *
 * 结构照搬参考项目的 ai-assistant：三层圆角壳体（机身 / 电视外框 / 屏幕玻璃）
 * + 一条挤出成型的圆角矩形 LED 灯带 + 贴着屏幕面的发光内容 + 屏内局部柔光。
 * 之所以不是"一块平面"：正交相机正对机身时，圆角盒体与 LED 环都没有透视，
 * 光照也只在正面上均匀铺开，看起来就是张图。这里用透视相机 + 默认倾角 +
 * 鼠标跟随转动，让侧面厚度、玻璃高光和灯带发光都能被读出来。
 *
 * 屏幕内容（表情 + 单次状态通知）走 CanvasTexture 而不是 DOM 叠层：
 * 机身会转动，DOM 层不跟随就会错位；贴图挂在几何体上则永远对齐，中文也清晰。
 */

/** 保留原机身比例，相机额外留白，缩小后转头也不会切到圆角。 */
const BODY = { width: 2.8, height: 2.15, depth: 2.0, radius: 0.52, segments: 28 } as const;
const FRONT_RIM = { width: 2.67, height: 2.02, z: 0.77, radius: 0.52, segments: 12 } as const;
const GLASS = { width: 2.38, height: 1.7, depth: 0.07, radius: 0.34 } as const;
const SCREEN = { width: 2.26, height: 1.6, radius: 0.3, z: 0.792 } as const;
const LED = {
  z: 0.8,
  depth: 0.02,
  outerHalfW: SCREEN.width / 2 - 0.055,
  outerHalfH: SCREEN.height / 2 - 0.055,
  outerRadius: SCREEN.radius - 0.055,
  stripWidth: 0.018,
} as const;

/** 尚未收到鼠标位置/减少动态时的展示倾角；不叠加到水平跟随角度上。 */
const BASE_TILT = { x: 0.1, y: -0.38 } as const;

/** 高分辨率屏幕纹理，让小尺寸下的眼型与短通知仍然清晰。 */
const TEXTURE_WIDTH = 384;
const TEXTURE_HEIGHT = 276;

/**
 * 表情眼睛的基准半径：所有表情的几何都以 r 为单位构图（`r * 0.62`、`-r * 0.9`…）。
 * 因此放大眼睛只需在 paintEye 里整体乘一次 EYE_SCALE，全部表情同步变大，
 * 不必逐个体调坐标。
 */
const EYE_RADIUS = 31;
/**
 * 眼睛整体放大倍数。1 是原始基线；先按「放大一倍」取 2，用户实测偏大后收回 1.5
 * （约当前尺寸的四分之三）。
 */
const EYE_SCALE = 1.5;
/**
 * 眼睛中心到屏中线的水平距离与中心高度。原间距 57，放大 1.5 倍时等比应约 85.5；
 * 这里取 87 仍略宽一点，同时让最宽的表情（burning 火焰眼、glare 眉线，
 * 半宽 ≈ 0.95r × EYE_SCALE + 描边）在 384 宽的纹理里留出侧边余量，不至于贴边。
 */
const EYE_CENTER_X = 87;
const EYE_CENTER_Y = 134;
/** 眼型发光模糊：canvas 的 shadowBlur 以设备像素计、不吃 CTM 缩放，需自己跟着倍数走。 */
const EYE_SHADOW_BLUR = 9 * EYE_SCALE;
const FONT_STACK = '-apple-system, "PingFang SC", "Hiragino Sans GB", sans-serif';
const MARQUEE_SPEED = 100;
/** 眼睛保留深蓝紫；外圈灯带独立使用粉色呼吸光。 */
const ROBOT_ACCENT = "#BDE1FF";
const LED_ACCENT = "#FF4DF2";

/** 局部柔光跟随灯带，并裁在黑色屏幕内，不对透明窗口做全屏 Bloom。 */
const LED_HALO_VERTEX = `
  varying vec2 vPosition;
  void main() {
    vPosition = position.xy;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;
const LED_HALO_FRAGMENT = `
  uniform vec3 uColor;
  uniform vec2 uHalfSize;
  uniform float uRadius;
  uniform vec2 uScreenHalfSize;
  uniform float uScreenRadius;
  uniform float uBreath;
  varying vec2 vPosition;
  void main() {
    vec2 q = abs(vPosition) - uHalfSize + uRadius;
    float distanceToRim = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - uRadius;
    float distanceSquared = distanceToRim * distanceToRim;
    float nearGlow = exp(-distanceSquared / 0.0015);
    float softGlow = exp(-distanceSquared / 0.015);
    vec2 screenQ = abs(vPosition) - uScreenHalfSize + uScreenRadius;
    float screenDistance = length(max(screenQ, 0.0)) + min(max(screenQ.x, screenQ.y), 0.0) - uScreenRadius;
    float screenMask = 1.0 - smoothstep(-0.025, 0.0, screenDistance);
    float alpha = (nearGlow * 0.28 + softGlow * 0.12) * uBreath * screenMask;
    vec3 color = mix(uColor, vec3(1.0), nearGlow * 0.08);
    gl_FragColor = vec4(color, min(alpha, 0.42));
    #include <colorspace_fragment>
  }
`;

/**
 * 菜单标签字号（纹理像素）。纹理 384 宽映射到屏上 69.7 逻辑 px，
 * 66px 纹理 ≈ 12px 逻辑 ≈ 3.2mm，屏宽刚好容 4 个汉字；
 * 原来的 25px 落到屏上只有 4.5px，等于认不出的糊点（REQ-157）。
 */
const MENU_FONT = 66;
/** 跑马灯同样提到 40px 纹理 ≈ 7.3px 逻辑 ≈ 1.9mm，滚动时至少能读出来。 */
const NOTICE_FONT = 40;
/** 页码点：11px 半径 → 屏上约 4px，太小就分不出当前在第几页。 */
const DOT_RADIUS = 11;
const DOT_GAP = 32;

interface LedPalette {
  main: number;
  intensity: number;
}

/** 保留菜单状态配色和运行强度；眼睛与灯带各自使用固定主题色。 */
function ledPalette(emotion: RobotEmotion): LedPalette {
  switch (emotion) {
    case "angry":
      return { main: 0xff4d4d, intensity: 3 };
    case "happy":
      return { main: 0x37f5c0, intensity: 2.1 };
    case "sleep":
      return { main: 0x4a7dff, intensity: 1.1 };
    case "loading":
      return { main: 0xffb454, intensity: 2.5 };
    case "surprised":
      return { main: 0xff7ae0, intensity: 2.6 };
    case "confused":
      return { main: 0xb07cff, intensity: 2 };
    case "jiong":
      return { main: 0xc8f24a, intensity: 2 };
    case "burning":
      return { main: 0xff7a1a, intensity: 3.4 };
    default:
      return { main: 0x4df0c4, intensity: 1.5 };
  }
}

function toneOf(palette: LedPalette): string {
  return `#${palette.main.toString(16).padStart(6, "0")}`;
}

/** 圆角矩形轮廓（顺时针），用于挤出 LED 环与屏幕面。 */
function traceRoundedRect(
  target: THREE.Shape | THREE.Path,
  x: number,
  y: number,
  width: number,
  height: number,
  radius: number,
  clockwise: boolean,
): void {
  const r = Math.min(radius, width / 2, height / 2);
  if (clockwise) {
    target.moveTo(x + r, y + height);
    target.lineTo(x + width - r, y + height);
    target.quadraticCurveTo(x + width, y + height, x + width, y + height - r);
    target.lineTo(x + width, y + r);
    target.quadraticCurveTo(x + width, y, x + width - r, y);
    target.lineTo(x + r, y);
    target.quadraticCurveTo(x, y, x, y + r);
    target.lineTo(x, y + height - r);
    target.quadraticCurveTo(x, y + height, x + r, y + height);
    return;
  }
  target.moveTo(x + r, y);
  target.lineTo(x + width - r, y);
  target.quadraticCurveTo(x + width, y, x + width, y + r);
  target.lineTo(x + width, y + height - r);
  target.quadraticCurveTo(x + width, y + height, x + width - r, y + height);
  target.lineTo(x + r, y + height);
  target.quadraticCurveTo(x, y + height, x, y + height - r);
  target.lineTo(x, y + r);
  target.quadraticCurveTo(x, y, x + r, y);
}

/** 上下按椭圆弧收拢；透明外壳用连续圆弧接入前面板，内胆保留原轮廓。 */
function createTaperedShellGeometry(
  withFrontRim = false,
  section: "full" | "crystal" | "chassis" = "full",
): THREE.BufferGeometry {
  const points = 96;
  const vertices: number[] = [];
  const indices: number[] = [];
  const capCenters: number[] = [];
  const rings: { width: number; height: number; bottom: number; radius: number; z: number }[] = [];
  if (withFrontRim) {
    // 四分之一椭圆：前端与面板相切，后端与机身侧壁相切，不再叠两块有台阶的玻璃。
    for (let ring = 0; ring < FRONT_RIM.segments; ring += 1) {
      const angle = ring / FRONT_RIM.segments * Math.PI / 2;
      const spread = Math.sin(angle);
      const width = THREE.MathUtils.lerp(FRONT_RIM.width, BODY.width, spread);
      const height = THREE.MathUtils.lerp(FRONT_RIM.height, BODY.height, spread);
      rings.push({
        width, height, bottom: -height / 2,
        radius: THREE.MathUtils.lerp(FRONT_RIM.radius, BODY.radius, spread),
        z: THREE.MathUtils.lerp(FRONT_RIM.z, 0.64, 1 - Math.cos(angle)),
      });
    }
  }
  for (let ring = 0; ring <= BODY.segments; ring += 1) {
    const angle = ring / BODY.segments * Math.PI / 2;
    const t = Math.sin(angle);
    const taper = 1 - Math.cos(angle);
    const width = BODY.width - 0.18 * taper;
    const top = BODY.height / 2 - 1.4 * taper;
    const bottom = -BODY.height / 2 + 0.25 * taper;
    const height = top - bottom;
    rings.push({ width, height, bottom, radius: BODY.radius, z: 0.64 - BODY.depth * t });
  }
  if (withFrontRim) {
    // 透明上壳和金属底板沿同一轮廓向内收，以底面和屏幕前缘为基准。
    for (const ring of rings) {
      ring.width *= 0.92;
      ring.height *= 0.96;
      ring.radius *= 0.92;
      ring.z = THREE.MathUtils.lerp(FRONT_RIM.z, ring.z, 0.95);
    }
  }
  rings.forEach(({ width, height, bottom, radius, z }, ring) => {
    const shape = new THREE.Shape();
    traceRoundedRect(shape, -width / 2, bottom, width, height,
      Math.min(radius, height * 0.45, width * 0.4), false);
    let contour = shape.getSpacedPoints(points).slice(0, points);
    const splitY = bottom + 0.22;
    if (section !== "full") {
      // 同一轮廓切成水晶上壳和实心金属底板，接缝沿原曲面贴合，不叠加第二层外框。
      const clipped: THREE.Vector2[] = [];
      const inside = (point: THREE.Vector2) => section === "chassis" ? point.y <= splitY : point.y >= splitY;
      for (let i = 0; i < contour.length; i += 1) {
        const a = contour[i];
        const b = contour[(i + 1) % contour.length];
        if (inside(a)) clipped.push(a);
        if (inside(a) !== inside(b)) {
          const t = (splitY - a.y) / (b.y - a.y);
          clipped.push(new THREE.Vector2(THREE.MathUtils.lerp(a.x, b.x, t), splitY));
        }
      }
      const profile = new THREE.Shape(clipped);
      profile.closePath();
      contour = profile.getSpacedPoints(points).slice(0, points);
    }
    capCenters.push(section === "full" ? bottom + height / 2
      : section === "chassis" ? bottom + 0.11 : (splitY + bottom + height) / 2);
    for (let i = 0; i < points; i += 1) {
      vertices.push(contour[i].x, contour[i].y, z);
    }
    if (ring > 0) {
      for (let i = 0; i < points; i += 1) {
        const next = (i + 1) % points;
        const a = (ring - 1) * points + i;
        const b = (ring - 1) * points + next;
        const c = ring * points + i;
        const d = ring * points + next;
        indices.push(a, c, b, b, c, d);
      }
    }
  });
  // 只封最前和最后一圈；前框与机身的接合处没有内部盖板或重叠面。
  for (const ring of [0, rings.length - 1]) {
    const start = ring * points;
    const center = vertices.length / 3;
    vertices.push(0, capCenters[ring], rings[ring].z);
    for (let i = 0; i < points; i += 1) {
      const next = (i + 1) % points;
      if (ring === 0) indices.push(center, start + i, start + next);
      else indices.push(center, start + next, start + i);
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(vertices, 3));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return geometry;
}

/** 水晶边缘保留轻微烟灰色，物理反射高光仍由原材质计算。 */
function shadeCrystalEdges(shader: Parameters<THREE.Material["onBeforeCompile"]>[0]): void {
  shader.fragmentShader = shader.fragmentShader.replace("#include <normal_fragment_maps>",
    `#include <normal_fragment_maps>
    float crystalCos = max(abs(dot(normal, normalize(vViewPosition))), 0.08);
    float crystalPath = min((1.0 / crystalCos - 1.0) * 0.11, 0.9);
    diffuseColor.rgb *= exp(-vec3(1.25, 1.05, 0.95) * crystalPath);
    float crystalEdge = smoothstep(0.35, 0.92, 1.0 - crystalCos);
    diffuseColor.a = mix(diffuseColor.a, 0.96, crystalEdge);`);
  shader.fragmentShader = shader.fragmentShader.replace("#include <transmission_fragment>",
    THREE.ShaderChunk.transmission_fragment.replace("material.transmission = transmission;",
      "material.transmission = transmission * (1.0 - crystalEdge * 0.65);"));
}

/** 薄面板用二维轮廓挤出：圆角不受面板厚度限制，边缘另加细小倒角。 */
function createRoundedPanelGeometry(panel: {
  width: number; height: number; depth: number; radius: number;
}): THREE.ExtrudeGeometry {
  const bevel = Math.min(0.025, panel.depth / 4);
  const width = panel.width - 2 * bevel;
  const height = panel.height - 2 * bevel;
  const depth = panel.depth - 2 * bevel;
  const shape = new THREE.Shape();
  traceRoundedRect(shape, -width / 2, -height / 2, width, height, panel.radius - bevel, false);
  const geometry = new THREE.ExtrudeGeometry(shape, {
    depth, bevelEnabled: true, bevelThickness: bevel, bevelSize: bevel,
    bevelSegments: 4, curveSegments: 24, steps: 1,
  });
  geometry.translate(0, 0, -depth / 2);
  return geometry;
}

/**
 * LED 环：外轮廓减内孔挤出成一条连续的圆角矩形灯带。
 * 内孔必须与外轮廓反向绕向，Three.js 才能正确三角化出"环"。
 */
function createLedFrameGeometry(): THREE.ExtrudeGeometry {
  const outerW = LED.outerHalfW * 2;
  const outerH = LED.outerHalfH * 2;
  const innerW = outerW - LED.stripWidth * 2;
  const innerH = outerH - LED.stripWidth * 2;

  const shape = new THREE.Shape();
  traceRoundedRect(shape, -outerW / 2, -outerH / 2, outerW, outerH, LED.outerRadius, false);

  const hole = new THREE.Path();
  traceRoundedRect(hole, -innerW / 2, -innerH / 2, innerW, innerH, Math.max(0.03, LED.outerRadius - LED.stripWidth), true);
  shape.holes.push(hole);

  return new THREE.ExtrudeGeometry(shape, { depth: LED.depth, bevelEnabled: false, curveSegments: 22 });
}

/**
 * 屏幕面：圆角矩形平面。ShapeGeometry 的 uv 直接用形状坐标，
 * 必须手动归一到 0..1，否则贴图会按世界坐标平铺成一团。
 */
function createScreenGeometry(): THREE.ShapeGeometry {
  const shape = new THREE.Shape();
  traceRoundedRect(shape, -SCREEN.width / 2, -SCREEN.height / 2, SCREEN.width, SCREEN.height, SCREEN.radius, false);

  const geometry = new THREE.ShapeGeometry(shape, 20);
  const position = geometry.attributes.position;
  const uv = geometry.attributes.uv as THREE.BufferAttribute;
  for (let i = 0; i < position.count; i += 1) {
    uv.setXY(
      i,
      (position.getX(i) + SCREEN.width / 2) / SCREEN.width,
      (position.getY(i) + SCREEN.height / 2) / SCREEN.height,
    );
  }
  uv.needsUpdate = true;
  return geometry;
}

function isBlinking(elapsed: number): boolean {
  const cycle = elapsed % 3.8;
  return cycle > 3.66;
}

interface ScreenSurface {
  canvas: HTMLCanvasElement;
  texture: THREE.CanvasTexture;
}

function createScreenSurface(): ScreenSurface {
  const canvas = document.createElement("canvas");
  canvas.width = TEXTURE_WIDTH;
  canvas.height = TEXTURE_HEIGHT;
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 4;
  return { canvas, texture };
}

/** #RRGGBB → "r, g, b"：光晕要用同色不同透明度叠在黑屏上。 */
function rgbTriplet(hex: string): string {
  const value = Number.parseInt(hex.slice(1), 16);
  return `${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}`;
}

/**
 * 眼睛的外发光（REQ-172）：眼型背后铺一层向外衰减的同色柔光，让深蓝眼在黑屏上
 * 看起来是「亮着」的，而不是贴了一块色。
 *
 * 不用 shadowBlur 代替：阴影是等距的一圈模糊，做不到内浓外透；而且下面的各个表情
 * 会改写 shadowBlur（glare / pleading 必须关掉才不糊住瞳孔）。
 *
 * 强度按基线尺寸定过档（当时纹理 384 宽映射到屏上约 70 逻辑 px、眼直径约 11px）
 * ：「1.7 倍半径 / 中心 0.13」在那个尺寸下才刚好是边缘一圈散开的光，再往上就变成
 * 霓虹灯，再往下就只剩抗锯齿般的柔边。眼睛整体按 EYE_SCALE 放大后光晕同比变宽、
 * alpha 保持不变，所以观感会比基线更亮：横向另压到 0.86 贴合竖椭圆眼型，
 * 仍保证两眼光晕之间留暗缝，不糊成一团亮块。
 */
function paintEyeGlow(ctx: CanvasRenderingContext2D, radius: number, tone: string, strength: number): void {
  if (strength <= 0.01) return;
  const rgb = rgbTriplet(tone);
  ctx.save();
  ctx.shadowBlur = 0;
  ctx.globalCompositeOperation = "lighter";
  ctx.scale(0.86, 1);

  const outer = radius * 1.7;
  const gradient = ctx.createRadialGradient(0, 0, radius * 0.55, 0, 0, outer);
  gradient.addColorStop(0, `rgba(${rgb}, ${0.13 * strength})`);
  gradient.addColorStop(0.4, `rgba(${rgb}, ${0.055 * strength})`);
  gradient.addColorStop(1, `rgba(${rgb}, 0)`);
  ctx.fillStyle = gradient;
  ctx.beginPath();
  ctx.arc(0, 0, outer, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

function paintEye(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  emotion: EyeExpression,
  side: "left" | "right",
  tone: string,
  elapsed: number,
): void {
  const r = EYE_RADIUS;
  ctx.save();
  ctx.translate(cx, cy);
  // 唯一的放大点：整套表情都以 r 为单位，这里统一缩放（描边随 CTM 一起变粗，
  // 眼型内部的绝对像素细节也同步放大），避免每个表情各写一套大号坐标。
  ctx.scale(EYE_SCALE, EYE_SCALE);
  ctx.strokeStyle = tone;
  ctx.fillStyle = tone;
  ctx.lineWidth = 7;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.shadowColor = tone;
  ctx.shadowBlur = EYE_SHADOW_BLUR;

  const blinking = emotion !== "loading" && emotion !== "sleep" && emotion !== "wink" && isBlinking(elapsed);
  if (blinking) {
    // 闭眼只剩一条线，光晕同比收窄，否则会读成「闭着眼还亮着一团」。
    paintEyeGlow(ctx, r, tone, 0.32);
    ctx.beginPath();
    ctx.moveTo(-r * 0.8, 2);
    ctx.lineTo(r * 0.8, 2);
    ctx.stroke();
    ctx.restore();
    return;
  }

  // 常态发光随眼型呼吸（1.5Hz）轻轻起伏 ±10%，静止时不会像一块死蓝。
  paintEyeGlow(ctx, r, tone, 1 + Math.sin(elapsed * 1.5) * 0.1);

  switch (emotion) {
    case "dizzy": {
      // 螺旋眼：随时间缓慢转动，缩小后仍保留两圈清楚的线条。
      ctx.rotate((side === "left" ? 1 : -1) * elapsed * 0.55);
      ctx.lineWidth = 5;
      ctx.beginPath();
      for (let i = 0; i <= 90; i += 1) {
        const progress = i / 90;
        const angle = progress * Math.PI * 4.5;
        const radius = 3 + progress * r * 0.82;
        const x = Math.cos(angle) * radius;
        const y = Math.sin(angle) * radius;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
      break;
    }
    case "unimpressed": {
      // 压低的半睁眼加一高一低的眼眉，表达无奈而非睡着。
      ctx.beginPath();
      ctx.moveTo(-r * 0.8, -3);
      ctx.lineTo(r * 0.8, -3);
      ctx.bezierCurveTo(r * 0.8, r * 0.8, -r * 0.8, r * 0.8, -r * 0.8, -3);
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(-r * 0.8, side === "left" ? -23 : -16);
      ctx.quadraticCurveTo(0, side === "left" ? -31 : -17, r * 0.8, -18);
      ctx.stroke();
      break;
    }
    case "glare": {
      ctx.beginPath();
      ctx.ellipse(0, 2, r * 0.84, r * 0.86, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.fillStyle = "#07100e";
      ctx.beginPath();
      ctx.ellipse(side === "left" ? 5 : -5, 2, 9, 12, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.shadowBlur = EYE_SHADOW_BLUR;
      ctx.beginPath();
      ctx.moveTo(-r * 0.9, side === "left" ? -32 : -18);
      ctx.lineTo(r * 0.9, side === "left" ? -18 : -32);
      ctx.stroke();
      break;
    }
    case "pleading": {
      ctx.beginPath();
      ctx.ellipse(0, 3, r * 0.82, r * 0.98, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.fillStyle = "#07100e";
      ctx.beginPath();
      ctx.ellipse(0, 3, r * 0.62, r * 0.76, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = tone;
      ctx.beginPath();
      ctx.ellipse(-7, -8, 8, 10, -0.25, 0, Math.PI * 2);
      ctx.ellipse(9, 14, 4, 5, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(-r * 0.8, side === "left" ? -27 : -36);
      ctx.quadraticCurveTo(0, -37, r * 0.8, side === "left" ? -36 : -27);
      ctx.stroke();
      break;
    }
    case "puzzled": {
      const large = side === "left";
      ctx.lineWidth = 6;
      ctx.beginPath();
      ctx.ellipse(0, large ? -4 : 5, r * (large ? 0.88 : 0.6),
        r * (large ? 0.92 : 0.64), 0, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.ellipse(Math.sin(elapsed * 1.4) * 6, large ? -4 : 5, 7, 10, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(-r * 0.7, large ? -37 : -24);
      ctx.quadraticCurveTo(0, large ? -43 : -26, r * 0.7, large ? -32 : -29);
      ctx.stroke();
      break;
    }
    case "furious": {
      const direction = side === "left" ? 1 : -1;
      ctx.scale(direction, 1);
      ctx.beginPath();
      ctx.moveTo(-r * 0.9, -r * 0.35);
      ctx.lineTo(r * 0.8, r * 0.18);
      ctx.quadraticCurveTo(r * 0.6, r * 0.9, -r * 0.75, r * 0.55);
      ctx.closePath();
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(-r * 0.9, -r * 0.9);
      ctx.lineTo(r * 0.8, -r * 0.25);
      ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.strokeStyle = "#07100e";
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.moveTo(-4, 5);
      ctx.lineTo(5, 15);
      ctx.moveTo(5, 5);
      ctx.lineTo(-4, 15);
      ctx.stroke();
      break;
    }
    case "wink": {
      ctx.beginPath();
      if (side === "right") {
        ctx.moveTo(-r * 0.8, -8);
        ctx.lineTo(r * 0.5, 2);
        ctx.lineTo(-r * 0.8, 12);
        ctx.stroke();
      } else {
        ctx.ellipse(0, 0, r * 0.55, r * 0.85, 0, 0, Math.PI * 2);
        ctx.fill();
      }
      break;
    }
    case "curious": {
      ctx.beginPath();
      ctx.ellipse(0, side === "left" ? -7 : 5,
        r * (side === "left" ? 0.72 : 0.48),
        r * (side === "left" ? 1 : 0.63), 0, 0, Math.PI * 2);
      ctx.fill();
      break;
    }
    case "attentive": {
      // 倾听（REQ-EMO-1）：比 idle 更圆更亮、眼位微微上抬——睁着在听，
      // 既不是 curious 的「一只眼放大」（好奇），也不是 focused 的「眯起来」（较劲）。
      ctx.beginPath();
      ctx.ellipse(0, -3, r * 0.78, r * 0.88, 0, 0, Math.PI * 2);
      ctx.fill();
      break;
    }
    case "focused": {
      ctx.rotate(side === "left" ? -0.1 : 0.1);
      ctx.beginPath();
      ctx.roundRect(-r * 0.8, -9, r * 1.6, 18, 9);
      ctx.fill();
      break;
    }
    case "drowsy": {
      ctx.beginPath();
      ctx.moveTo(-r * 0.7, -3);
      ctx.lineTo(r * 0.7, -3);
      ctx.bezierCurveTo(r * 0.7, r * 0.8, -r * 0.7, r * 0.8, -r * 0.7, -3);
      ctx.fill();
      break;
    }
    case "sparkle": {
      // 四角星眼：短暂亮起，缩小后也有清楚的轮廓。
      ctx.beginPath();
      for (let i = 0; i < 8; i += 1) {
        const angle = -Math.PI / 2 + i * Math.PI / 4;
        const radius = i % 2 === 0 ? r : r * 0.34;
        const x = Math.cos(angle) * radius;
        const y = Math.sin(angle) * radius;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.fill();
      break;
    }
    case "happy": {
      ctx.beginPath();
      ctx.moveTo(-r * 0.85, 7);
      ctx.quadraticCurveTo(0, -r * 0.8, r * 0.85, 7);
      ctx.stroke();
      break;
    }
    case "sleep": {
      ctx.beginPath();
      ctx.moveTo(-r * 0.75, 1);
      ctx.quadraticCurveTo(0, 9 + Math.sin(elapsed * 1.2) * 3, r * 0.75, 1);
      ctx.stroke();
      break;
    }
    case "angry": {
      ctx.beginPath();
      if (side === "left") {
        ctx.moveTo(-r * 0.8, -r * 0.4);
        ctx.lineTo(r * 0.7, r * 0.42);
      } else {
        ctx.moveTo(-r * 0.7, r * 0.42);
        ctx.lineTo(r * 0.8, -r * 0.4);
      }
      ctx.stroke();
      break;
    }
    case "jiong": {
      ctx.beginPath();
      if (side === "left") {
        ctx.moveTo(-r * 0.6, -r * 0.5);
        ctx.lineTo(r * 0.85, r * 0.35);
      } else {
        ctx.moveTo(-r * 0.85, r * 0.35);
        ctx.lineTo(r * 0.6, -r * 0.5);
      }
      ctx.stroke();
      break;
    }
    case "loading": {
      const start = (elapsed * 4.5) % (Math.PI * 2);
      ctx.lineWidth = 8;
      ctx.beginPath();
      ctx.arc(0, 0, r * 0.82, start, start + Math.PI * 1.2);
      ctx.stroke();
      break;
    }
    case "surprised": {
      ctx.beginPath();
      ctx.ellipse(0, 0, r * 0.76, r * 1.02, 0, 0, Math.PI * 2);
      ctx.fill();
      break;
    }
    case "confused": {
      if (side === "left") {
        ctx.beginPath();
        ctx.ellipse(0, 0, r * 0.8, r * 0.8, 0, 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.beginPath();
        ctx.ellipse(0, 3, r * 0.34, r * 0.4, 0, 0, Math.PI * 2);
        ctx.fill();
      }
      break;
    }
    case "burning": {
      ctx.beginPath();
      ctx.moveTo(0, -r * 1.1);
      ctx.quadraticCurveTo(r * 0.95, -r * 0.12, r * 0.62, r * 0.62);
      ctx.quadraticCurveTo(0, r * 1.05, -r * 0.62, r * 0.62);
      ctx.quadraticCurveTo(-r * 0.95, -r * 0.12, 0, -r * 1.1);
      ctx.fill();
      break;
    }
    case "idle":
    default: {
      // 常态为圆润竖椭圆，取消水滴眼顶端的尖角。
      ctx.beginPath();
      ctx.ellipse(0, 0, r * 0.62, r * 0.95, 0, 0, Math.PI * 2);
      ctx.fill();
      break;
    }
  }
  ctx.restore();
}

/** 屏幕当前该画什么：表情态只看情绪，菜单态看翻到哪一页，放片时整屏让给视频帧。 */
interface ScreenState {
  menuOpen: boolean;
  pageLabel: string;
  pageIndex: number;
  pageCount: number;
  pressed: boolean;
  /** 非空时这一帧画视频；清空后自动退回菜单标签或表情。 */
  media: ScreenMedia | null;
  /** 最近一次翻页/进出菜单的起点；绘制层据此算过渡进度。 */
  transition: ScreenTransition | null;
  /** 语音会话阶段（REQ-159）：非 idle 时整屏让给聆听/思考/播报图形。 */
  voice: VoiceSessionState;
  speechTone: string | null;
  userSpeaking: boolean;
  toolProgress: VoiceToolProgress | null;
  progressAt: number;
  english: boolean;
}

/** 绘制层每帧用的状态：在 ScreenState 之上多一个 0..1 的过渡进度。 */
interface ScreenFrameState extends Omit<ScreenState, "transition"> {
  transition: (ScreenTransition & { progress: number }) | null;
  /** 当前语音形态已持续的秒数：图形靠它做 0.28s 入场，不硬切。 */
  voiceAge: number;
}

/** 标签中心高度：276 高的纹理里留 34px 给页码点，文字略高于正中更稳。 */
const MENU_TEXT_Y = 124;
/** 过渡位移约一个字高：滑出时能看出「整页在走」，而不是原地淡出。 */
const MENU_SLIDE = 92;

function paintMenuLabel(
  ctx: CanvasRenderingContext2D, label: string, x: number, y: number, tone: string, alpha: number,
): void {
  if (!label || alpha <= 0.01) return;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.font = `600 ${MENU_FONT}px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = tone;
  ctx.shadowColor = tone;
  ctx.shadowBlur = 14;
  ctx.fillText(label, x, y);
  ctx.restore();
}

/**
 * 菜单态：一屏一项。屏只有 18.4×13.1mm，放两个目标就都低于指腹宽度了，
 * 所以这里只画一个 66px 标签 + 底部页码点，翻页靠上下滑动。
 *
 * 翻页走位移过渡而不是直接换字：49px 高的屏上瞬切会被读成「点了没反应」。
 */
function paintMenuPage(
  ctx: CanvasRenderingContext2D, width: number, height: number, screen: ScreenFrameState, tone: string,
): void {
  // 按下整屏提亮：这是「已经点到」的唯一即时反馈，屏幕太小放不下按钮态。
  if (screen.pressed) {
    ctx.fillStyle = "rgba(120, 255, 214, 0.18)";
    ctx.fillRect(0, 0, width, height);
  }

  const transition = screen.transition;
  const active = transition ? easeOutCubic(transition.progress) : 1;
  // 上滑看下一项 = 整页向上走；下滑看上一项 = 整页向下走。
  const travel = transition?.direction === "next" ? -MENU_SLIDE : MENU_SLIDE;

  if (transition) {
    paintMenuLabel(ctx, transition.fromLabel, width / 2, MENU_TEXT_Y + travel * active, tone, 1 - active);
  }
  const incoming = transition ? -travel * (1 - active) : 0;
  paintMenuLabel(ctx, screen.pageLabel, width / 2, MENU_TEXT_Y + incoming, tone, transition ? active : 1);

  // 页码点：暗点常驻，亮点在上一页与当前页之间滑过去，翻页方向一眼能看出来。
  const total = Math.max(1, screen.pageCount);
  const startX = width / 2 - ((total - 1) * DOT_GAP) / 2;
  const dotY = height - 34;
  for (let i = 0; i < total; i += 1) {
    ctx.beginPath();
    ctx.arc(startX + i * DOT_GAP, dotY, DOT_RADIUS - 2, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(190, 226, 216, 0.55)";
    ctx.fill();
  }
  const from = transition ? transition.fromPageIndex : screen.pageIndex;
  const markerX = startX + (from + (screen.pageIndex - from) * active) * DOT_GAP;
  ctx.beginPath();
  ctx.arc(markerX, dotY, DOT_RADIUS, 0, Math.PI * 2);
  ctx.fillStyle = tone;
  ctx.fill();
}

/**
 * 屏内影片帧（REQ-158）。
 *
 * 纹理 384×276，片子是 640×360 或 480×480：这里按「完整画面 + 留黑」缩放，不做铺满裁切——
 * 屏只有指甲盖大，再横竖裁掉一截就只剩中间一条认不出内容，留黑边反而更像小电视。
 * 视频帧由 render 循环每帧 drawImage 上来，与表情/菜单共用同一层扫描线。
 */
function paintScreenMedia(
  ctx: CanvasRenderingContext2D, width: number, height: number,
  media: ScreenMedia, video: HTMLVideoElement | null,
): void {
  ctx.fillStyle = "#04090e";
  ctx.fillRect(0, 0, width, height);

  const vw = video?.videoWidth ?? 0;
  const vh = video?.videoHeight ?? 0;
  if (video && vw > 0 && vh > 0) {
    const scale = Math.min(width / vw, height / vh);
    const dw = vw * scale;
    const dh = vh * scale;
    try {
      ctx.drawImage(video, (width - dw) / 2, (height - dh) / 2, dw, dh);
    } catch {
      // 首帧还没解码完时 drawImage 会抛错，下一帧再试即可。
    }
  }

  ctx.fillStyle = "rgba(120, 255, 214, 0.05)";
  for (let y = 0; y < height; y += 4) ctx.fillRect(0, y, width, 1);

  if (!media.playing) {
    const cx = width / 2;
    const cy = height / 2;
    ctx.save();
    ctx.fillStyle = "rgba(211, 244, 235, 0.92)";
    ctx.shadowColor = "rgba(0, 0, 0, 0.65)";
    ctx.shadowBlur = 14;
    if (media.ended) {
      // 播完画三角：再点一下会换一段重放——这一下也仍然要用户自己按。
      const size = 96;
      ctx.beginPath();
      ctx.moveTo(cx - size / 2 + 6, cy - size / 2);
      ctx.lineTo(cx + size / 2 + 6, cy);
      ctx.lineTo(cx - size / 2 + 6, cy + size / 2);
      ctx.closePath();
      ctx.fill();
    } else {
      // 暂停画两竖线：屏缩到 1/2 倍时，角标那种小图标根本认不出来。
      const barW = 20;
      const barH = 88;
      ctx.fillRect(cx - 10 - barW, cy - barH / 2, barW, barH);
      ctx.fillRect(cx + 10, cy - barH / 2, barW, barH);
    }
    ctx.restore();
  }
}

function paintScreen(
  surface: ScreenSurface, mood: RobotMood, emotion: EyeExpression, intensity: number,
  elapsed: number, noticeAge: number, pointer: CompanionPointer, reducedMotion: boolean,
  screen: ScreenFrameState, video: HTMLVideoElement | null,
): void {
  const ctx = surface.canvas.getContext("2d");
  if (!ctx) return;
  const width = surface.canvas.width;
  const height = surface.canvas.height;
  const palette = ledPalette(mood.emotion);
  const tone = mood.attention ? "#ffb454" : toneOf(palette);
  // 眼睛固定深蓝紫，告警仍由眼型和状态文案表达。
  const eyeTone = ROBOT_ACCENT;

  ctx.clearRect(0, 0, width, height);

  // 屏幕底色：冷色渐变 + 扫描线，模拟 CRT 玻璃而不是纯黑卡片。
  const background = ctx.createLinearGradient(0, 0, width * 0.3, height);
  background.addColorStop(0, "#07100e");
  background.addColorStop(0.55, "#08151a");
  background.addColorStop(1, "#04090e");
  ctx.fillStyle = background;
  ctx.fillRect(0, 0, width, height);

  ctx.fillStyle = "rgba(120, 255, 214, 0.045)";
  for (let y = 0; y < height; y += 4) ctx.fillRect(0, y, width, 1);

  // 放片时整屏让给视频帧：菜单标签、页码点、表情都先退场，屏上只留画面。
  if (screen.media) {
    paintScreenMedia(ctx, width, height, screen.media, video);
    surface.texture.needsUpdate = true;
    return;
  }

  if (screen.menuOpen) {
    paintMenuPage(ctx, width, height, screen, tone);
    surface.texture.needsUpdate = true;
    return;
  }

  // 语音三态不再整屏替掉表情（REQ-159 的 2026-11 调整）：它嵌进两眼下方的凹槽，
  // 眼神和「在听 / 在想 / 在说」同时可读。仍占整屏的只有真实工具步骤——
  // 那条要一行文字，小洞里放不下。菜单优先级最高：那是用户刚按下屏幕的反馈。
  const voiceMode = voiceScreenMode(screen.voice);
  const step = screen.toolProgress;
  let stepOnScreen = false;
  if (voiceMode !== "idle" && step) {
    stepOnScreen = voiceMode === "thinking" ||
      (voiceMode === "listening" && step.tool === "wait_for_user_response" && step.remaining_ms !== undefined);
  }
  if (stepOnScreen && step) {
    paintToolProgress(ctx, width, step,
      (step.elapsed_ms + Math.max(0, performance.now() - screen.progressAt)) / 1000, screen.english, LED_ACCENT);
    surface.texture.needsUpdate = true;
    return;
  }

  // 语音投影先画、眼睛后画：眼型会盖住投影两侧，读成「投影在眼睛后面」。
  // 顺序即层级——同一张纹理上没法靠 z 排序，只能靠绘制先后。
  if (voiceMode !== "idle") {
    paintVoiceStatus(ctx, width, voiceMode, elapsed, screen.voiceAge, reducedMotion, tone, LED_ACCENT, VOICE_INSET);
  }

  // 刚从菜单退回表情：整层淡入，别从菜单标签硬切到眼睛。
  ctx.save();
  ctx.globalAlpha = screen.transition ? easeOutCubic(screen.transition.progress) : 1;

  // 视线轻轻跟随光标；睡眠时不漂移，避免闭眼仍在追人的违和感。
  const gazeX = emotion === "sleep" || reducedMotion ? 0 : pointer.x * 10;
  const gazeY = emotion === "sleep" || reducedMotion ? 0 : pointer.y * 6;
  // 情绪强度带进呼吸幅度（REQ-EMO-1）：情绪高时眼睛明显更「活」，
  // 不然内在情绪只表现为「换了个眼型」，看不出程度差别。静息时回到原来的 1.4。
  const breath = Math.sin(elapsed * 1.5) * (1.4 + intensity * 2);
  paintEye(ctx, width / 2 - EYE_CENTER_X + gazeX, EYE_CENTER_Y + gazeY + breath, emotion, "left", eyeTone, elapsed);
  paintEye(ctx, width / 2 + EYE_CENTER_X + gazeX, EYE_CENTER_Y + gazeY + breath, emotion, "right", eyeTone, elapsed);
  // 只播当前状态一次。轮询中的目标描述/原因更新不重启通知。
  ctx.font = `500 ${NOTICE_FONT}px ${FONT_STACK}`;
  const textWidth = ctx.measureText(mood.state).width;
  const duration = reducedMotion ? 4 : (width + textWidth) / MARQUEE_SPEED;
  // 语音态下屏底让给凹槽，跑马灯不再压在上面（状态文案另有徽标出口）。
  if (voiceMode === "idle" && noticeAge >= 0 && noticeAge < duration) {
    ctx.save();
    ctx.beginPath();
    ctx.rect(20, 202, width - 40, 58);
    ctx.clip();
    ctx.globalAlpha = Math.min(1, noticeAge / 0.25, (duration - noticeAge) / 0.35);
    ctx.fillStyle = "#d3f4eb";
    ctx.textAlign = reducedMotion ? "center" : "left";
    const x = reducedMotion ? width / 2 : width - 20 - noticeAge * MARQUEE_SPEED;
    ctx.fillText(mood.state, x, 242);
    ctx.restore();
  }
  ctx.restore();

  // 玻璃反光压在最上层：眼睛和投影都被它盖住一角，才读成「都在玻璃后面」。
  if (voiceMode !== "idle") {
    paintGlassSheen(ctx, width, TEXTURE_HEIGHT);
  }

  surface.texture.needsUpdate = true;
}

function ScreenFace({ mood, screenRef, pressedRef, pointerRef, hoveredRef, activityRef, sleepingRef, reducedMotion, videoRef, emotionRef }: {
  mood: RobotMood;
  /** 菜单态与翻页位置走 ref：翻页和按下不该让 3D 场景重建。 */
  screenRef: MutableRefObject<ScreenState>;
  pressedRef: MutableRefObject<boolean>;
  pointerRef: MutableRefObject<CompanionPointer>;
  hoveredRef: MutableRefObject<boolean>;
  activityRef: MutableRefObject<number>;
  sleepingRef: MutableRefObject<boolean>;
  reducedMotion: boolean;
  /** 屏内影片的播放器实例：只在绘制层读取当前帧，DOM 上不可见。 */
  /** 内在情绪（REQ-EMO-1）：组件层按真实事件写，绘制层每帧推进衰减后读。 */
  emotionRef: MutableRefObject<EmotionState>;
  videoRef: MutableRefObject<HTMLVideoElement | null>;
}) {
  const surface = useMemo(createScreenSurface, []);
  const geometry = useMemo(createScreenGeometry, []);
  const idleExpressionAt = useMemo(() => createIdleExpressionPlayer(), []);
  const moodRef = useRef(mood);
  const noticeRef = useRef({ key: "", since: 0 });
  const paintedAtRef = useRef(0);
  /** 上一次的语音形态与切换时刻：图形入场时间由状态变化算，而不是每帧重来。 */
  const voiceRef = useRef<{ mode: VoiceScreenMode; since: number }>({ mode: "idle", since: 0 });

  moodRef.current = mood;

  useEffect(
    () => () => {
      surface.texture.dispose();
      geometry.dispose();
    },
    [geometry, surface],
  );

  useFrame(() => {
    // R3F 在 never/always 切换时会归零 clock；绘制节流和入场起点必须共用连续时钟。
    const elapsed = performance.now() / 1000;
    const current = moodRef.current;
    const key = `${current.state}:${current.attention}`;
    if (noticeRef.current.key !== key) noticeRef.current = { key, since: elapsed };
    // 30fps 足够表达眨眼与通知，不必每帧上传纹理。
    if (elapsed - paintedAtRef.current < 1 / 30) return;
    paintedAtRef.current = elapsed;
    // 过渡进度按真实时钟算：翻页动画不该被 Canvas 帧率或场景暂停拖慢。
    const base = screenRef.current;
    const started = base.transition;
    const progress = started ? (performance.now() - started.startedAt) / MENU_SWIPE_MS : 1;
    // 语音形态一变就记起点：入场只跟「进入这个形态」有关，与情绪变化无关。
    const voiceMode = voiceScreenMode(base.voice);
    if (isVoiceInteractionActive(voiceMode, base.userSpeaking)) activityRef.current = performance.now();
    if (voiceRef.current.mode !== voiceMode) voiceRef.current = { mode: voiceMode, since: elapsed };
    // 情绪按真实时钟衰减（REQ-EMO-1）：页面隐藏再回来会一次性散掉，不在帧率里累积。
    const emotionState = decayEmotion(emotionRef.current, performance.now());
    emotionRef.current = emotionState;
    const expression = selectEyeExpression({
      mood: current, elapsed,
      idleSeconds: Math.max(0, performance.now() - activityRef.current) / 1000,
      hovered: hoveredRef.current, reducedMotion,
      emotion: emotionState,
      voice: voiceMode,
      speechTone: base.speechTone,
      userSpeaking: base.userSpeaking,
      idleExpressionAt,
    });
    paintScreen(surface, current, expression, emotionIntensity(emotionState), reducedMotion ? 0 : elapsed,
      elapsed - noticeRef.current.since, pointerRef.current, reducedMotion, {
        ...base,
        pressed: pressedRef.current,
        transition: started
          ? { ...started, progress }
          : null,
        voiceAge: elapsed - voiceRef.current.since,
      }, videoRef.current);
    // 被动开麦也可以休息，灯带与屏幕共用实际显示的睡眠状态。
    sleepingRef.current = expression === "sleep" && !base.menuOpen && progress >= 1;
  }, -1); // 先绘制眼睛，再让同帧灯带读取实际显示的睡眠状态。

  return (
    <mesh geometry={geometry} position={[0, 0, SCREEN.z]}>
      <meshBasicMaterial map={surface.texture} transparent toneMapped={false} />
    </mesh>
  );
}

/** 光标偏移：宿主在系统层读到的归一化指针位置，-1 左/上，1 右/下（REQ-152）。 */
interface CompanionPointer {
  x: number;
  y: number;
  tracked: boolean;
}

/** 本地生成柔光棚反射，让金属和玻璃表面有圆润高光；不下载 HDR 资源。 */
function StudioEnvironment() {
  const { gl, scene } = useThree();
  useEffect(() => {
    const previous = scene.environment;
    const room = new RoomEnvironment();
    const generator = new THREE.PMREMGenerator(gl);
    const environment = generator.fromScene(room, 0.04);
    scene.environment = environment.texture;
    room.dispose();
    generator.dispose();
    return () => {
      scene.environment = previous;
      environment.dispose();
    };
  }, [gl, scene]);
  return null;
}

/**
 * 头部变体在标题栏里是常驻的，但「常驻」不等于「每帧都画」（REQ-ROBOT-HEADER）：
 * 没有悬停、也没在说话时把它降到 demand，再用一个 0.5 秒的节拍推进一次，
 * 这样表情不会僵在半眨眼的帧上，而常驻开销从 60fps 掉到 2fps。
 */
function HeadIdleTick({ awake }: { awake: boolean }) {
  const { invalidate } = useThree();
  useEffect(() => {
    if (awake) return;
    const timer = window.setInterval(() => invalidate(), 500);
    return () => window.clearInterval(timer);
  }, [awake, invalidate]);
  return null;
}

/**
 * 头部变体的取景（REQ-ROBOT-HEADER）：机身在纵向偏移 0.35，屏幕面在 z=0.792。
 * 相机退到 3.9 时可视半高约 1.07，屏幕（半高 0.8）占七成，四周还留得下机身圆角的转动。
 */
const HEAD_FOCUS = { x: 0, y: 0.35, z: SCREEN.z } as const;
const HEAD_CAMERA: [number, number, number] = [0, HEAD_FOCUS.y, 3.9];

/**
 * R3F 的 camera 属性只能给位置与 fov，朝向永远看向世界原点；屏幕在纵向偏上，
 * 照默认朝向取景会把它推到画面上缘。这里每帧把视线钉回屏幕中心。
 */
function HeadFocus() {
  const { camera } = useThree();
  useFrame(() => { camera.lookAt(HEAD_FOCUS.x, HEAD_FOCUS.y, HEAD_FOCUS.z); });
  return null;
}

function RobotShell({
  mood,
  screenRef,
  pressedRef,
  pointerRef,
  hoveredRef,
  activityRef,
  reducedMotion,
  videoRef,
  emotionRef,
  head,
}: {
  mood: RobotMood;
  screenRef: MutableRefObject<ScreenState>;
  pressedRef: MutableRefObject<boolean>;
  pointerRef: MutableRefObject<CompanionPointer>;
  hoveredRef: MutableRefObject<boolean>;
  activityRef: MutableRefObject<number>;
  reducedMotion: boolean;
  videoRef: MutableRefObject<HTMLVideoElement | null>;
  /** 内在情绪（REQ-EMO-1）：屏幕表情的唯一来源，由组件层的事件刺激更新。 */
  emotionRef: MutableRefObject<EmotionState>;
  /** 只露屏幕（REQ-ROBOT-HEADER）：不画手脚，机身也不带展示倾角。 */
  head: boolean;
}) {
  const groupRef = useRef<THREE.Group>(null);
  const ledRef = useRef<THREE.MeshStandardMaterial>(null);
  const sleepingRef = useRef(false);
  const bodyMotion = useMemo(() => createBodyMotionPlayer(), []);
  const bodyPoseRef = useRef(restingBodyPose());
  const haloUniforms = useMemo(() => ({
    uColor: { value: new THREE.Color(LED_ACCENT) },
    uHalfSize: { value: new THREE.Vector2(LED.outerHalfW - LED.stripWidth / 2, LED.outerHalfH - LED.stripWidth / 2) },
    uRadius: { value: LED.outerRadius - LED.stripWidth / 2 },
    uScreenHalfSize: { value: new THREE.Vector2(SCREEN.width / 2, SCREEN.height / 2) },
    uScreenRadius: { value: SCREEN.radius },
    uBreath: { value: 0 },
  }), []);

  const geometries = useMemo(
    () => ({
      core: createTaperedShellGeometry(),
      body: createTaperedShellGeometry(true, "crystal"),
      chassis: createTaperedShellGeometry(true, "chassis"),
      glass: createRoundedPanelGeometry(GLASS),
      led: createLedFrameGeometry(),
    }),
    [],
  );

  useEffect(
    () => () => {
      geometries.core.dispose();
      geometries.body.dispose();
      geometries.chassis.dispose();
      geometries.glass.dispose();
      geometries.led.dispose();
    },
    [geometries],
  );

  useFrame((_, delta) => {
    const elapsed = reducedMotion ? 0 : performance.now() / 1000;
    const palette = ledPalette(mood.emotion);
    const screen = screenRef.current;
    const pose = bodyMotion(performance.now() / 1000, {
      voice: voiceScreenMode(screen.voice), userSpeaking: screen.userSpeaking,
      idleSeconds: Math.max(0, performance.now() - activityRef.current) / 1000,
      sleeping: sleepingRef.current,
      restrained: head || reducedMotion || screen.menuOpen || pressedRef.current || !!screen.media,
    });
    bodyPoseRef.current = pose;

    const group = groupRef.current;
    if (group) {
      // 收到宿主位置后以正面为中心左右对称跟随；展示倾角不再抵消一侧转角。
      // 头部变体不跟随光标（REQ-ROBOT-HEADER）：画框刚刚好装下屏幕，转 35° 就把它转出画外，
      // 而且标题栏里的图标跟着鼠标晃只会让人读不清状态。
      const pointer = head || reducedMotion ? { x: 0, y: 0, tracked: false } : pointerRef.current;
      const targetY = head
        ? 0
        : pointer.tracked ? THREE.MathUtils.clamp(pointer.x, -1, 1) * 0.62 : BASE_TILT.y;
      const targetX = head ? 0 : BASE_TILT.x + pointer.y * 0.22;
      // Frame-rate independent damping keeps a turn continuous when speech,
      // rest or pointer tracking interrupts an idle gesture.
      const step = Math.min(delta, 0.05);
      group.rotation.y = THREE.MathUtils.damp(group.rotation.y, THREE.MathUtils.clamp(targetY + pose.yaw, -0.68, 0.68), 5, step);
      group.rotation.x = THREE.MathUtils.damp(group.rotation.x, targetX + pose.pitch, 5, step);
      group.rotation.z = THREE.MathUtils.damp(group.rotation.z, pose.roll, 5, step);
      group.position.x = THREE.MathUtils.damp(group.position.x, pose.x, 4, step);
      group.position.y = THREE.MathUtils.damp(group.position.y, pose.y, 4, step);
    }

    // 四秒一轮，从完全透明亮起再淡出；灯带和屏内光晕同相，暗部不残留颜色。
    const breath = sleepingRef.current
      ? (reducedMotion ? 0.65 : (1 - Math.cos(elapsed * Math.PI / 2)) / 2)
      : 0;
    // 灯带作为氛围光，让眼睛保持视觉主角；呼吸最高点也不过曝。
    haloUniforms.uBreath.value = breath;
    if (ledRef.current) {
      ledRef.current.color.set(LED_ACCENT);
      ledRef.current.emissive.set(LED_ACCENT);
      ledRef.current.opacity = breath * 0.58;
      ledRef.current.emissiveIntensity = breath * Math.min(1.1, 0.35 + palette.intensity * 0.2);
    }

  });

  return (
    <>
      {/* 柔光棚照亮透明薄壳与银灰内胆，保留曲面的折射和边缘高光。 */}
      <directionalLight position={[2.6, 3.4, 4.6]} intensity={2} color="#fff5e5" />
      <directionalLight position={[-2.8, -1.1, 3.2]} intensity={0.8} color="#bcefff" />

      <group ref={groupRef} name="companion-body" rotation={head ? [0, 0, 0] : [BASE_TILT.x, BASE_TILT.y, 0]}>
        <mesh geometry={geometries.core} scale={0.84}>
          <meshStandardMaterial color="#b7b7b7" metalness={0.75} roughness={0.3} />
        </mesh>
        {/* 头部变体不画手脚：画框只装得下屏幕，手脚落在画外也白算一遍骨骼动画。 */}
        {head ? null : <CompanionRobotLimbs hoveredRef={hoveredRef} sleepingRef={sleepingRef}
          reducedMotion={reducedMotion} bodyPoseRef={bodyPoseRef} />}
        <mesh geometry={geometries.chassis}>
          <meshStandardMaterial color="#a2a8ad" metalness={0.75} roughness={0.3} />
        </mesh>
        <mesh geometry={geometries.body}>
          <meshPhysicalMaterial
            color="#ffffff"
            onBeforeCompile={shadeCrystalEdges}
            transmission={1}
            thickness={0.16}
            ior={1.48}
            depthWrite={false}
            metalness={0}
            roughness={0.1}
            clearcoat={0.65}
            clearcoatRoughness={0.06}
            envMapIntensity={0.65}
            transparent
            opacity={0.3}
            emissiveIntensity={0}
          />
        </mesh>

        <mesh geometry={geometries.glass} position={[0, 0, 0.75]}>
          <meshPhysicalMaterial
            color="#05070c"
            metalness={0.42}
            roughness={0.1}
            clearcoat={1}
            clearcoatRoughness={0.05}
            ior={1.52}
          />
        </mesh>

        <ScreenFace mood={mood} screenRef={screenRef} pressedRef={pressedRef}
          pointerRef={pointerRef} hoveredRef={hoveredRef} activityRef={activityRef}
          sleepingRef={sleepingRef} reducedMotion={reducedMotion} videoRef={videoRef}
          emotionRef={emotionRef} />

        {/* LED 灯带：自发光 + toneMapped=false，才有力气穿透玻璃高光。 */}
        <mesh geometry={geometries.led} position={[0, 0, LED.z - LED.depth / 2]}>
          <meshStandardMaterial
            ref={ledRef}
            color={LED_ACCENT}
            emissive={LED_ACCENT}
            emissiveIntensity={0}
            transparent
            opacity={0}
            depthWrite={false}
            toneMapped={false}
            side={THREE.DoubleSide}
          />
        </mesh>

        {/* 黑屏内侧的局部光晕：近处亮、远处柔，中心留空以保持表情清晰。 */}
        <mesh position={[0, 0, LED.z + LED.depth]} renderOrder={2}>
          <planeGeometry args={[SCREEN.width, SCREEN.height]} />
          <shaderMaterial
            uniforms={haloUniforms}
            vertexShader={LED_HALO_VERTEX}
            fragmentShader={LED_HALO_FRAGMENT}
            transparent
            depthWrite={false}
            depthTest={false}
            toneMapped={false}
          />
        </mesh>

      </group>
    </>
  );
}

/** 挂件自己取数：收起态不渲染工作台，状态必须自给。3 秒一轮，挂件不该太吵。 */
function useCompanionMood(): { mood: RobotMood; pending: number } {
  const t = useT();
  const [desire, setDesire] = useState<CompanionDesire | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let cancelled = false;

    const load = async () => {
      try {
        const next = await getCompanionDesire();
        if (cancelled) return;
        setDesire(next);
        setConnected(true);
      } catch {
        if (!cancelled) setConnected(false);
      }
    };

    void load();
    const timer = window.setInterval(() => void load(), 3000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  const mood = useMemo(() => describeRobotMood({ desire, connected, t }), [desire, connected, t]);
  // 待定数量的唯一来源就是 desire；取不到时按 0 处理，那一页会整页消失。
  const pending = desire?.goal_agenda?.pending_decision_count ?? 0;
  return useMemo(() => ({ mood, pending }), [mood, pending]);
}

export default function CompanionRobot({ onExpand, onVoice, onShowBubble, voiceState = "idle", voiceProgress = null, emotion = null, speechTone = null, userSpeaking = false, voiceActivityAt = 0, variant = "full" }: {
  onExpand: () => void;
  onVoice: () => void;
  /** 屏上「对话」页：唤出桌面气泡（REQ-173）。与表情态轻点不是同一件事。 */
  onShowBubble: () => void;
  /** 语音会话阶段（REQ-159）：屏幕据此显示聆听/思考/播报图形；idle 时仍是表情。 */
  voiceState?: VoiceSessionState;
  voiceProgress?: VoiceToolProgress | null;
  /** 后端情绪快照（REQ-EMO-2）；为空表示当前没有语音对话，机器人回到安静基线。 */
  emotion?: VoiceEmotionState | null;
  /** 当前音频段的语气，播放结束/中断即清空。 */
  speechTone?: string | null;
  /** VAD 确认用户正在发言，而不是麦克风仅处于开启状态。 */
  userSpeaking?: boolean;
  /** 实际转写、回复或输入变化的标记；只用来触发唤醒，不混用墙钟与动画时钟。 */
  voiceActivityAt?: number;
  /**
   * 画面范围（REQ-ROBOT-HEADER）：`full` 是挂件态全身，机身手脚齐全；
   * `head` 只留屏幕，给工作台标题栏那种几十像素高的位置用——缩到那么小以后
   * 手脚只是几个像素的噪点，不如把屏幕填满容器。
   */
  variant?: "full" | "head";
}) {
  const head = variant === "head";
  const { mood, pending } = useCompanionMood();
  const t = useT();
  const progressRef = useRef({ value: voiceProgress, at: performance.now() });
  if (progressRef.current.value !== voiceProgress) progressRef.current = { value: voiceProgress, at: performance.now() };
  const hoveredRef = useRef(false);
  const activityRef = useRef(performance.now());
  const wake = useCallback(() => { activityRef.current = performance.now(); }, []);

  // 真实状态变化会唤醒；相同状态的三秒轮询不会重置休息计时。
  useEffect(wake, [wake, mood.state, mood.emotion, mood.attention]);
  // 帧循环暂停时也记住语音开始/结束；结束后重新计算完整的清醒时长。
  useEffect(wake, [wake, voiceState, userSpeaking, voiceActivityAt]);

  /**
   * 内在情绪（REQ-EMO-1）：屏上的表情从这份状态来，不再是 60 秒相位轮播。
   * 只有真实发生的事能推动它——语音阶段、工具步骤结局、目标状态、用户靠过来。
   */
  const emotionRef = useRef<EmotionState>(neutralEmotion(performance.now()));
  /** 同一种刺激 1.5 秒内不重复施加：三秒一轮的 desire 轮询不该把情绪顶到饱和。 */
  const lastStimulusRef = useRef<{ event: EmotionEvent | null; at: number }>({ event: null, at: 0 });
  const stimulate = useCallback((event: EmotionEvent) => {
    const now = performance.now();
    if (lastStimulusRef.current.event === event && now - lastStimulusRef.current.at < 1500) return;
    lastStimulusRef.current = { event, at: now };
    emotionRef.current = applyEmotionEvent(emotionRef.current, event, now);
  }, []);

  /**
   * 情绪真源在后端（REQ-EMO-2）：语气、推理温度与这张脸都从同一份快照来。
   *
   * REQ-EMO-1 阶段这里是本地累加的——语音阶段、工具步骤结局、desire 状态各
   * stimulate 一次。只有一张脸的时候那样够用，但后端一旦按情绪改语气和温度，
   * 两处独立累加就会分裂：机器人嘴里不耐烦、眼睛还在笑，而且线上问题无法复现
   * （两边的事件顺序不同）。所以那三条来源全部撤掉，改成消费后端快照。
   */
  const emotionSnapshotRef = useRef<VoiceEmotionState | null>(null);
  useEffect(() => {
    if (emotion === emotionSnapshotRef.current) return;
    emotionSnapshotRef.current = emotion;
    emotionRef.current = emotion ? fromServerEmotion(emotion, performance.now()) : neutralEmotion(performance.now());
  }, [emotion]);

  // 工具步骤的结局不再由前端计入情绪：后端处理同一批 tool_progress 时已经刺激过
  // 一次（dialogue.emit_event），两处都算就是双份，而且前端看到的步数被渲染节流截断过。

  // desire 状态不再推动情绪：它描述的是「任务处于什么状态」，后端的 tool/goal
  // 事件已经覆盖同一件事。两套输入并行，眼型与语气就会各走各的。
  /** 屏幕两态：表情（空闲）与菜单（一屏一项）。菜单靠上下滑动翻页。 */
  const pages = useMemo(() => buildScreenPages(pending, t), [pending, t]);
  const [menuOpen, setMenuOpen] = useState(false);
  const [rawPageIndex, setPageIndex] = useState(0);
  const pageIndex = clampPage(rawPageIndex, pages.length);
  const activePage = pages[pageIndex];

  /**
   * 屏内影片（REQ-158）：播放器是一个不可见的 video 节点，绘制层每帧把当前帧
   * drawImage 进屏幕纹理。状态放这里而不是绘制层，手势与绘制才共用同一份「在放哪一段」。
   */
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [media, setMedia] = useState<ScreenMedia | null>(null);
  const mediaRef = useRef(media);
  mediaRef.current = media;
  /** 「影片」页此刻是否还在屏上：选片对话框回来时据此判断要不要起播。 */
  const onVideoPageRef = useRef(false);
  onVideoPageRef.current = menuOpen && activePage?.id === "video";
  const pressedRef = useRef(false);
  const [reducedMotion, setReducedMotion] = useState(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [visible, setVisible] = useState(() => !document.hidden);
  /** 头部变体是否该按全速画：悬停或语音进行中。挂件态恒为 false（它本来就该是活的）。 */
  const [headAwake, setHeadAwake] = useState(false);
  /** 真值：head 之外一律按全速画，行为与改动前完全一致。 */
  const headAwakeNow = head && (headAwake || isVoiceInteractionActive(voiceScreenMode(voiceState), userSpeaking));

  useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onMotion = () => setReducedMotion(media.matches);
    const onVisibility = () => setVisible(!document.hidden);
    media.addEventListener("change", onMotion);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      media.removeEventListener("change", onMotion);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);
  // 光标偏移走 ref 而不是 state：70ms 一次的事件不该触发 React 重渲染。
  const pointerRef = useRef<CompanionPointer>({ x: 0, y: 0, tracked: false });

  useEffect(() => {
    let disposed = false;
    let unlisten: (() => void) | undefined;
    void listen<[number, number]>("companion-pointer", (event) => {
      const [x, y] = event.payload;
      pointerRef.current = { x, y, tracked: true };
      if (Math.hypot(x, y) <= 0.55) activityRef.current = performance.now();
    }).then((stop) => {
      if (disposed) stop();
      else unlisten = stop;
    });
    return () => {
      disposed = true;
      unlisten?.();
    };
  }, []);

  // 菜单态与翻页位置交给 3D 绘制层读：按下反馈也不该触发 React 重渲染。
  const swipeAnimRef = useRef<ScreenTransition | null>(null);
  const screenRef = useRef<ScreenState>({
    menuOpen: false, pageLabel: "", pageIndex: 0, pageCount: 1, pressed: false, media: null, transition: null,
    voice: voiceState, speechTone, userSpeaking, toolProgress: voiceProgress, progressAt: progressRef.current.at, english: document.documentElement.lang.startsWith("en"),
  });
  screenRef.current = {
    menuOpen,
    pageLabel: activePage?.label ?? "",
    pageIndex,
    pageCount: pages.length,
    pressed: pressedRef.current,
    media,
    transition: swipeAnimRef.current,
    voice: voiceState, speechTone, userSpeaking, toolProgress: voiceProgress, progressAt: progressRef.current.at, english: document.documentElement.lang.startsWith("en"),
  };

  /**
   * 播完就停在最后一帧，不自动续播：片子只能由用户点「影片」页发起，
   * 挂件在表情态常驻时不该自己又放起来。
   */
  const handleClipEnded = useCallback(() => {
    setMedia((prev) => markMediaEnded(prev));
  }, []);

  /**
   * 挑一部用户自己电脑上的视频来放。屏幕不内置任何影片：
   * 点「影片」页 → 系统文件框 → 选中的文件经 asset 协议交给 video 节点。
   *
   * 选片在用户手势里发起，但 play() 落在对话框关闭之后，WKWebView 未必还认这是用户操作；
   * 被拦下就把状态留在暂停，用户再点一下（那一下是真实手势）就能播。
   */
  const pickLocalVideo = useCallback(async () => {
    const picked = await openDialog({
      multiple: false,
      directory: false,
      title: t("companion.screen.video_pick_title"),
      filters: [{ name: t("companion.screen.video_pick_filter"), extensions: ["mp4", "mov", "m4v", "webm"] }],
    });
    if (typeof picked !== "string" || !picked) return;
    // 文件框是模态的：等它关掉时，菜单可能已经超时收起或翻到别的页了。
    if (!onVideoPageRef.current) return;
    const el = videoRef.current;
    if (!el) return;
    const src = convertFileSrc(picked);
    const next = toggleScreenMedia(mediaRef.current, src);
    if (!next) return;
    if (el.dataset.src === src) {
      // 同一部再看一遍：从头放，不要卡在结尾那一帧。
      el.currentTime = 0;
    } else {
      el.dataset.src = src;
      el.src = src;
    }
    setMedia(next);
    try {
      await el.play();
    } catch {
      setMedia((prev) => (prev && prev.src === src ? { ...prev, playing: false } : prev));
    }
  }, [t]);

  /** 停片（离开影片页、退出菜单、打开工作台）：解出来的画面与声音一起收掉。 */
  useEffect(() => {
    if (!media) videoRef.current?.pause();
  }, [media]);

  /** 离开「影片」页、退出菜单或打开工作台都停片：屏还给表情，也不必在后台继续解码。 */
  useEffect(() => {
    setMedia((prev) => clearMediaOffPage(prev, menuOpen, activePage?.id));
  }, [menuOpen, activePage?.id]);

  /** 菜单 8 秒没动就收回表情：挂件长期停在菜单页会挡住情绪表达。放片时不收，播完照旧收。 */
  useEffect(() => {
    if (!menuOpen || (media && !media.ended)) return;
    const timer = window.setTimeout(() => setMenuOpen(false), 8000);
    return () => window.clearTimeout(timer);
  }, [menuOpen, pageIndex, media]);

  /** 轻点：表情态直接开始语音；菜单态执行当前页。 */
  const activate = useCallback(() => {
    if (!menuOpen) {
      onVoice();
      return;
    }
    const page = pages[clampPage(pageIndex, pages.length)];
    // 「影片」就地放，不把人送走：屏幕本身就是播放器，放的是用户自己电脑里的视频。
    if (page?.id === "video") {
      const current = mediaRef.current;
      // 没片源、或上一部已播完：弹系统文件框让用户挑一部自己的视频。
      if (!current || current.ended) {
        void pickLocalVideo();
        return;
      }
      const next = toggleScreenMedia(current, null);
      if (!next) return;
      const el = videoRef.current;
      if (next.playing) {
        // 必须在这一个手势里同步调用 play()：WKWebView 只对用户操作放行带声播放，
        // 挪到 effect 里异步调用会被策略拦下，屏上只剩一个暂停标记。
        void el?.play().catch(() => {
          setMedia((prev) => (prev ? { ...prev, playing: false } : prev));
        });
      } else {
        el?.pause();
      }
      setMedia(next);
      return;
    }
    setMenuOpen(false);
    // 「对话」唤出桌面气泡（REQ-173）：表情态轻点已经能开始/结束语音，
    // 这一页再做同一件事就只是重复；其余页仍把人送去完整工作台。
    if (page?.id === "talk") onShowBubble();
    else onExpand();
  }, [menuOpen, onVoice, onExpand, onShowBubble, pages, pageIndex, pickLocalVideo]);

  /**
   * 菜单导航（REQ-199 起由屏幕上的鼠标滚轮触发，原先是上下滑动）：
   * 表情态进菜单，菜单态翻页，第一页继续往前滚退回表情。
   * 每次真的换了页面都记一次过渡起点，绘制层据此做 200ms 位移动画。
   */
  const swipe = useCallback((direction: SwipeDirection) => {
    if (direction === "none") return;
    // 语音会话进行中，这块屏是状态指示器：手势不能把它换成菜单，
    // 否则屏幕被菜单盖住 8 秒，看起来就像「语音还在，界面却卡住了」。
    if (voiceState !== "idle") return;
    const now = performance.now();
    if (!menuOpen) {
      // 表情态上下滑动都进菜单：滑了没反应比多进一次菜单更让人困惑。
      swipeAnimRef.current = { fromLabel: "", fromPageIndex: 0, direction, startedAt: now };
      setMenuOpen(true);
      setPageIndex(0);
      return;
    }
    const outcome = stepMenu(pageIndex, pages.length, direction);
    if (outcome.kind === "exit") {
      // 第一页再下滑就退回表情，不必等 8 秒超时——真机上这条是缺口。
      swipeAnimRef.current = {
        fromLabel: pages[pageIndex]?.label ?? "", fromPageIndex: pageIndex,
        direction: "prev", startedAt: now,
      };
      setMenuOpen(false);
      return;
    }
    if (outcome.kind === "hold") return;
    swipeAnimRef.current = {
      fromLabel: pages[pageIndex]?.label ?? "", fromPageIndex: pageIndex, direction, startedAt: now,
    };
    setPageIndex(outcome.index);
  }, [menuOpen, pageIndex, pages, voiceState]);

  const openMenu = useCallback(() => {
    // 语音态下菜单同样让位：右键也不该把状态图形顶掉。
    if (voiceState !== "idle") return;
    // 右键是从外部进来的，不该带着上一次翻页的动画。
    swipeAnimRef.current = null;
    setMenuOpen(true);
    setPageIndex(0);
  }, [voiceState]);

  return (
    <div className={head ? "companion-robot companion-robot--head" : "companion-robot"}
      onPointerEnter={() => { hoveredRef.current = true; if (head) setHeadAwake(true); wake(); stimulate("petted"); }}
      onPointerMove={wake}
      onPointerDownCapture={wake}
      onKeyDownCapture={wake}
      onFocusCapture={wake}
      onPointerLeave={() => { hoveredRef.current = false; if (head) setHeadAwake(false); }}
    >
      <Canvas
        className="companion-robot__canvas"
        camera={head ? { position: HEAD_CAMERA, fov: 38 } : { position: [0, 0, 6.5], fov: 38 }}
        frameloop={!visible ? "never" : headAwakeNow ? "always" : head ? "demand" : "always"}
        gl={{ alpha: true, antialias: true }}
        // 头部变体的画布只有几十像素高：2 倍密度换不来可见的锐度，只多出四倍像素填充。
        dpr={head ? [1, 1.5] : [1, 2]}
      >
        {head && <HeadFocus />}
        {head && <HeadIdleTick awake={headAwakeNow} />}
        {/* 棚照保留水晶头部透射与金属手脚的反射层次。 */}
        <StudioEnvironment />
        <ambientLight intensity={0.35} />
        <hemisphereLight intensity={0.6} groundColor="#8bbdb6" color="#fff9ed" />
        <pointLight position={[10, 10, 10]} intensity={1} />
        <pointLight position={[-10, -10, -10]} intensity={0.5} color="#001133" />
        <group position={[0, 0.35, 0]}>
          <RobotShell mood={mood} screenRef={screenRef} pressedRef={pressedRef}
            pointerRef={pointerRef} hoveredRef={hoveredRef} activityRef={activityRef} reducedMotion={reducedMotion}
            videoRef={videoRef} emotionRef={emotionRef} head={head} />
        </group>
      </Canvas>

      {/* 语音关闭态（REQ-292）：右上角一个带斜线的麦克风，点它就是把语音打开。
          只在未激活时出现——正在听 / 在想 / 在说的状态由屏幕本身表达，不必再叠一个控件。 */}
      {voiceState === "idle" ? (
        <button
          type="button"
          className="companion-robot__mic-off"
          onClick={onVoice}
          aria-label={t("companion.bubble.dialog_label")}
          title={t("companion.bubble.dialog_label")}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="M12 3.6a2.9 2.9 0 0 1 2.9 2.9v5a2.9 2.9 0 0 1-5.8 0v-5A2.9 2.9 0 0 1 12 3.6Z" />
            <path d="M6.6 11.4a5.4 5.4 0 0 0 10.8 0M12 16.9v2.9M9.4 19.8h5.2" />
            <path className="companion-robot__mic-off-slash" d="M4.4 4.4 19.6 19.6" />
          </svg>
        </button>
      ) : null}

      {/*
        屏内影片的播放器实体：不进布局、不接指针，只作为屏幕纹理的帧源。
        不静音——只在用户点「影片」页那一下起播，play() 落在手势里，WKWebView 才放行有声播放。
      */}
      <video
        ref={videoRef}
        className="companion-robot__media"
        playsInline
        preload="auto"
        aria-hidden="true"
        onEnded={handleClipEnded}
      />

      {/* 外壳原生拖动层：机身（非屏幕）区域走原生拖动；屏幕自己区分轻点与拖动（REQ-199）。 */}
      {head ? null : <div className="companion-robot__drag" data-tauri-drag-region aria-hidden />}
      {head ? (
        // 头部变体（REQ-ROBOT-HEADER）：画框里只有屏幕，点它就是开/停语音；
        // 菜单手势与窗口拖动在标题栏里都没有意义，所以不挂 Handle。
        <button
          type="button"
          className="companion-robot__head-hit"
          onClick={onVoice}
          aria-label={t("companion.bubble.dialog_label")}
          title={voiceProgress?.label ?? voiceStateMeta(voiceState, t).label}
        />
      ) : (
        <CompanionRobotHandle
          state={mood.state}
          menuOpen={menuOpen}
          pageLabel={activePage?.label ?? ""}
          pageIndex={pageIndex}
          pageCount={pages.length}
          onActivate={activate}
          onSwipe={swipe}
          onExpand={onExpand}
          onOpenMenu={openMenu}
          onPressedChange={(pressed) => { pressedRef.current = pressed; }}
        />
      )}

      <span className="sr-only" role="status">{voiceProgress?.label ?? mood.state}</span>
    </div>
  );
}
