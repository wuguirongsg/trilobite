import { Canvas, useFrame } from "@react-three/fiber";
import { listen } from "@tauri-apps/api/event";
import { useEffect, useMemo, useRef, useState, type MutableRefObject } from "react";
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { getCompanionDesire, type CompanionDesire } from "./companionMessagesClient";
import { describeRobotMood, type RobotEmotion, type RobotMood } from "./companionStatusText";
import "./companionRobot.css";

/**
 * 桌面小机器人（REQ-152）。
 *
 * 结构照搬参考项目的 ai-assistant：三层圆角壳体（机身 / 电视外框 / 屏幕玻璃）
 * + 一条挤出成型的圆角矩形 LED 灯带 + 贴着屏幕面的发光内容 + 点光源溢出。
 * 之所以不是"一块平面"：正交相机正对机身时，圆角盒体与 LED 环都没有透视，
 * 光照也只在正面上均匀铺开，看起来就是张图。这里用透视相机 + 默认倾角 +
 * 鼠标跟随转动，让侧面厚度、玻璃高光和灯带发光都能被读出来。
 *
 * 屏幕内容（表情 + 单次状态通知）走 CanvasTexture 而不是 DOM 叠层：
 * 机身会转动，DOM 层不跟随就会错位；贴图挂在几何体上则永远对齐，中文也清晰。
 */

/** 保留原机身比例，相机额外留白，缩小后转头也不会切到圆角。 */
const BODY = { width: 2.8, height: 2.15, depth: 1.55, radius: 0.5, segments: 6 } as const;
const BEZEL = { width: 2.63, height: 1.98, depth: 0.16, radius: 0.34 } as const;
const GLASS = { width: 2.38, height: 1.7, depth: 0.07, radius: 0.22 } as const;
const SCREEN = { width: 2.26, height: 1.6, radius: 0.2, z: 0.792 } as const;
const LED = {
  z: 0.8,
  depth: 0.02,
  outerHalfW: 1.23,
  outerHalfH: 0.89,
  outerRadius: 0.19,
  stripWidth: 0.05,
} as const;

/** 静止时的倾角：一出现就是 3/4 视角，不靠用户先把鼠标移上去才"变立体"。 */
const BASE_TILT = { x: 0.075, y: -0.2 } as const;

/** 高分辨率屏幕纹理，让小尺寸下的眼型与短通知仍然清晰。 */
const TEXTURE_WIDTH = 384;
const TEXTURE_HEIGHT = 276;
const FONT_STACK = '-apple-system, "PingFang SC", "Hiragino Sans GB", sans-serif';
const MARQUEE_SPEED = 100;

interface LedPalette {
  main: number;
  intensity: number;
}

/** 情绪配色：直接决定 LED 环、屏幕辉光与点光源，三处同步才不会打架。 */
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

/** 机身下方的柔和落影：一张径向渐变贴图，替代不存在的系统投影。 */
function createShadowTexture(): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 256;
  canvas.height = 96;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    const gradient = ctx.createRadialGradient(128, 48, 6, 128, 48, 120);
    gradient.addColorStop(0, "rgba(0, 0, 0, 0.55)");
    gradient.addColorStop(0.55, "rgba(0, 0, 0, 0.22)");
    gradient.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = gradient;
    ctx.save();
    ctx.translate(128, 48);
    ctx.scale(1, 0.38);
    ctx.translate(-128, -48);
    ctx.fillRect(0, 0, 256, 96);
    ctx.restore();
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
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

function paintEye(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  emotion: RobotEmotion,
  side: "left" | "right",
  tone: string,
  elapsed: number,
): void {
  const r = 27;
  ctx.save();
  ctx.translate(cx, cy);
  ctx.strokeStyle = tone;
  ctx.fillStyle = tone;
  ctx.lineWidth = 7;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.shadowColor = tone;
  ctx.shadowBlur = 9;

  const blinking = emotion !== "loading" && emotion !== "sleep" && isBlinking(elapsed);
  if (blinking) {
    ctx.beginPath();
    ctx.moveTo(-r * 0.8, 2);
    ctx.lineTo(r * 0.8, 2);
    ctx.stroke();
    ctx.restore();
    return;
  }

  switch (emotion) {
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
      // 上尖下圆的眼型，对齐参考项目 idle 的水滴轮廓。
      ctx.beginPath();
      ctx.moveTo(0, -r * 1.15);
      ctx.quadraticCurveTo(r * 0.95, -r * 0.28, r * 0.6, r * 0.62);
      ctx.quadraticCurveTo(0, r * 1.12, -r * 0.6, r * 0.62);
      ctx.quadraticCurveTo(-r * 0.95, -r * 0.28, 0, -r * 1.15);
      ctx.fill();
      break;
    }
  }
  ctx.restore();
}

function paintMouth(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  emotion: RobotEmotion,
  tone: string,
  elapsed: number,
): void {
  ctx.save();
  ctx.translate(cx, cy);
  ctx.strokeStyle = tone;
  ctx.fillStyle = tone;
  ctx.lineWidth = 6;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.shadowColor = tone;
  ctx.shadowBlur = 8;

  if (emotion === "loading") {
    // 频谱条：比转圈更能表达"在忙但没有卡死"。
    for (let i = 0; i < 5; i += 1) {
      const phase = elapsed * 7 + i * 0.9;
      const height = 6 + (Math.sin(phase) * 0.5 + 0.5) * 18;
      const x = (i - 2) * 11;
      ctx.beginPath();
      ctx.roundRect(x - 2.5, -height / 2, 5, height, 2.5);
      ctx.fill();
    }
    ctx.restore();
    return;
  }

  switch (emotion) {
    case "happy": {
      ctx.beginPath();
      ctx.moveTo(-16, -2);
      ctx.quadraticCurveTo(0, 16, 16, -2);
      ctx.stroke();
      break;
    }
    case "angry": {
      ctx.beginPath();
      ctx.moveTo(-13, 9);
      ctx.quadraticCurveTo(0, -3, 13, 9);
      ctx.stroke();
      break;
    }
    case "sleep": {
      ctx.beginPath();
      ctx.ellipse(0, 0, 5, 5 + Math.sin(elapsed * 1.2) * 2, 0, 0, Math.PI * 2);
      ctx.stroke();
      break;
    }
    case "confused": {
      ctx.beginPath();
      ctx.moveTo(-13, 2);
      ctx.quadraticCurveTo(-6, 10, 0, 2);
      ctx.quadraticCurveTo(6, -6, 13, 2);
      ctx.stroke();
      break;
    }
    case "surprised": {
      ctx.beginPath();
      ctx.ellipse(0, 2, 8, 10, 0, 0, Math.PI * 2);
      ctx.stroke();
      break;
    }
    case "jiong": {
      ctx.beginPath();
      ctx.moveTo(-12, -4);
      ctx.lineTo(-12, 8);
      ctx.lineTo(12, 8);
      ctx.lineTo(12, -4);
      ctx.stroke();
      break;
    }
    case "burning": {
      ctx.beginPath();
      ctx.ellipse(0, 4, 14, 10, 0, 0, Math.PI * 2);
      ctx.fill();
      break;
    }
    case "idle":
    default: {
      ctx.beginPath();
      ctx.moveTo(-11, 2);
      ctx.quadraticCurveTo(0, 10, 11, 2);
      ctx.stroke();
      break;
    }
  }
  ctx.restore();
}

function paintScreen(
  surface: ScreenSurface, mood: RobotMood, emotion: RobotEmotion,
  elapsed: number, noticeAge: number, pointer: CompanionPointer, reducedMotion: boolean,
): void {
  const ctx = surface.canvas.getContext("2d");
  if (!ctx) return;
  const width = surface.canvas.width;
  const height = surface.canvas.height;
  const palette = ledPalette(emotion);
  const tone = mood.attention ? "#ffb454" : toneOf(palette);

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

  // 视线轻轻跟随光标；睡眠时不漂移，避免闭眼仍在追人的违和感。
  const gazeX = emotion === "sleep" || reducedMotion ? 0 : pointer.x * 10;
  const gazeY = emotion === "sleep" || reducedMotion ? 0 : pointer.y * 6;
  const breath = Math.sin(elapsed * 1.5) * 1.8;
  paintEye(ctx, width / 2 - 55 + gazeX, 111 + gazeY + breath, emotion, "left", tone, elapsed);
  paintEye(ctx, width / 2 + 55 + gazeX, 111 + gazeY + breath, emotion, "right", tone, elapsed);
  paintMouth(ctx, width / 2 + gazeX * 0.45, 169 + gazeY * 0.45 + breath, emotion, tone, elapsed);

  if (emotion === "sleep" && !reducedMotion) {
    const phase = (elapsed % 3.6) / 3.6;
    ctx.save();
    ctx.globalAlpha = Math.sin(phase * Math.PI) * 0.65;
    ctx.fillStyle = tone;
    ctx.font = `500 24px ${FONT_STACK}`;
    ctx.fillText("z", 278 + phase * 12, 88 - phase * 24);
    ctx.restore();
  }

  // 只播当前状态一次。轮询中的目标描述/原因更新不重启通知。
  ctx.font = `500 25px ${FONT_STACK}`;
  const textWidth = ctx.measureText(mood.state).width;
  const duration = reducedMotion ? 4 : (width + textWidth) / MARQUEE_SPEED;
  if (noticeAge >= 0 && noticeAge < duration) {
    ctx.save();
    ctx.beginPath();
    ctx.rect(20, 214, width - 40, 40);
    ctx.clip();
    ctx.globalAlpha = Math.min(1, noticeAge / 0.25, (duration - noticeAge) / 0.35);
    ctx.fillStyle = "#d3f4eb";
    ctx.textAlign = reducedMotion ? "center" : "left";
    const x = reducedMotion ? width / 2 : width - 20 - noticeAge * MARQUEE_SPEED;
    ctx.fillText(mood.state, x, 244);
    ctx.restore();
  }

  surface.texture.needsUpdate = true;
}

function ScreenFace({ mood, pointerRef, hoveredRef, reducedMotion }: {
  mood: RobotMood;
  pointerRef: MutableRefObject<CompanionPointer>;
  hoveredRef: MutableRefObject<boolean>;
  reducedMotion: boolean;
}) {
  const surface = useMemo(createScreenSurface, []);
  const geometry = useMemo(createScreenGeometry, []);
  const moodRef = useRef(mood);
  const noticeRef = useRef({ key: "", since: 0 });
  const paintedAtRef = useRef(0);

  moodRef.current = mood;

  useEffect(
    () => () => {
      surface.texture.dispose();
      geometry.dispose();
    },
    [geometry, surface],
  );

  useFrame((state) => {
    const elapsed = state.clock.getElapsedTime();
    const current = moodRef.current;
    const key = `${current.state}:${current.attention}`;
    if (noticeRef.current.key !== key) noticeRef.current = { key, since: elapsed };
    // 30fps 足够表达眨眼与通知，不必每帧上传纹理。
    if (elapsed - paintedAtRef.current < 1 / 30) return;
    paintedAtRef.current = elapsed;
    // 待机有短暂的好奇与微笑；工作/告警表情保留真实语义，不随机轮播情绪。
    const quiet = !current.attention && ["idle", "sleep", "happy"].includes(current.emotion);
    const phase = elapsed % 18;
    let emotion = current.emotion;
    if (quiet && hoveredRef.current) emotion = "happy";
    else if (quiet && !reducedMotion) {
      if (phase > 13 && phase < 14.4) emotion = "happy";
      else if (current.emotion === "sleep" && phase > 6 && phase < 10) emotion = "idle";
    }
    paintScreen(surface, current, emotion, reducedMotion ? 0 : elapsed,
      elapsed - noticeRef.current.since, pointerRef.current, reducedMotion);
  });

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
}

function RobotShell({
  mood,
  pointerRef,
  hoveredRef,
  reducedMotion,
}: {
  mood: RobotMood;
  pointerRef: MutableRefObject<CompanionPointer>;
  hoveredRef: MutableRefObject<boolean>;
  reducedMotion: boolean;
}) {
  const groupRef = useRef<THREE.Group>(null);
  const ledRef = useRef<THREE.MeshStandardMaterial>(null);
  const glowRef = useRef<THREE.PointLight>(null);

  const geometries = useMemo(
    () => ({
      body: new RoundedBoxGeometry(BODY.width, BODY.height, BODY.depth, BODY.segments, BODY.radius),
      bezel: new RoundedBoxGeometry(BEZEL.width, BEZEL.height, BEZEL.depth, 5, BEZEL.radius),
      glass: new RoundedBoxGeometry(GLASS.width, GLASS.height, GLASS.depth, 5, GLASS.radius),
      led: createLedFrameGeometry(),
      shadow: createShadowTexture(),
    }),
    [],
  );

  useEffect(
    () => () => {
      geometries.body.dispose();
      geometries.bezel.dispose();
      geometries.glass.dispose();
      geometries.led.dispose();
      geometries.shadow.dispose();
    },
    [geometries],
  );

  useFrame((state) => {
    const elapsed = reducedMotion ? 0 : state.clock.getElapsedTime();
    const palette = ledPalette(mood.emotion);

    const group = groupRef.current;
    if (group) {
      // 默认倾角 + 光标跟随：偏移由宿主在系统层读光标后推过来，鼠标不在窗口里也能跟。
      const pointer = reducedMotion ? { x: 0, y: 0 } : pointerRef.current;
      const targetY = BASE_TILT.y + pointer.x * 0.5;
      const targetX = BASE_TILT.x + pointer.y * 0.28;
      group.rotation.y = THREE.MathUtils.lerp(group.rotation.y, targetY, 0.08);
      group.rotation.x = THREE.MathUtils.lerp(group.rotation.x, targetX, 0.08);
      group.position.y = Math.sin(elapsed * 1.4) * 0.025;
      group.rotation.z = reducedMotion ? 0 : Math.sin(elapsed * 0.65) * 0.018;
    }

    if (ledRef.current) {
      const pulse = 1.05 + Math.sin(elapsed * 2.6) * 0.26;
      ledRef.current.color.setHex(palette.main);
      ledRef.current.emissive.setHex(palette.main);
      ledRef.current.emissiveIntensity = pulse * Math.min(2.4, 0.6 + palette.intensity * 0.4);
    }

    if (glowRef.current) {
      glowRef.current.color.setHex(palette.main);
      glowRef.current.intensity = palette.intensity * (0.85 + Math.sin(elapsed * 3.1) * 0.15);
    }
  });

  return (
    <>
      {/* 主光偏左上，让圆角壳体的高光落在同一侧；补光带冷色，压出金属层次。 */}
      <directionalLight position={[2.6, 3.4, 4.6]} intensity={1.4} color="#ffffff" />
      <directionalLight position={[-2.8, -1.1, 3.2]} intensity={0.5} color="#c8d8f4" />

      {/* 落影画在机身之后：没有系统窗口阴影时，这一层让它看起来是浮着的。 */}
      <mesh position={[0, -1.12, -0.85]}>
        <planeGeometry args={[2.5, 0.95]} />
        <meshBasicMaterial map={geometries.shadow} transparent depthWrite={false} toneMapped={false} />
      </mesh>

      <group ref={groupRef} rotation={[BASE_TILT.x, BASE_TILT.y, 0]}>
        <mesh geometry={geometries.body}>
          <meshPhysicalMaterial
            color="#262b34"
            metalness={0.5}
            roughness={0.32}
            clearcoat={0.55}
            clearcoatRoughness={0.24}
          />
        </mesh>

        <mesh geometry={geometries.bezel} position={[0, 0, 0.66]}>
          <meshPhysicalMaterial
            color="#15181e"
            metalness={0.9}
            roughness={0.28}
            clearcoat={0.4}
            clearcoatRoughness={0.3}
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

        <ScreenFace mood={mood} pointerRef={pointerRef} hoveredRef={hoveredRef} reducedMotion={reducedMotion} />

        {/* LED 灯带：自发光 + toneMapped=false，才有力气穿透玻璃高光。 */}
        <mesh geometry={geometries.led} position={[0, 0, LED.z - LED.depth / 2]}>
          <meshStandardMaterial
            ref={ledRef}
            color="#4df0c4"
            emissive="#4df0c4"
            emissiveIntensity={1.6}
            toneMapped={false}
            side={THREE.DoubleSide}
          />
        </mesh>

        <pointLight ref={glowRef} position={[0, 0, 1.15]} distance={4} decay={2} />
      </group>
    </>
  );
}

/** 挂件自己取数：收起态不渲染工作台，状态必须自给。3 秒一轮，挂件不该太吵。 */
function useCompanionMood(): RobotMood {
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

  return useMemo(() => describeRobotMood({ desire, connected }), [desire, connected]);
}

export default function CompanionRobot({ onExpand }: { onExpand: () => void }) {
  const mood = useCompanionMood();
  const hoveredRef = useRef(false);
  const [reducedMotion, setReducedMotion] = useState(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [visible, setVisible] = useState(() => !document.hidden);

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
  const pointerRef = useRef<CompanionPointer>({ x: 0, y: 0 });

  useEffect(() => {
    let disposed = false;
    let unlisten: (() => void) | undefined;
    void listen<[number, number]>("companion-pointer", (event) => {
      const [x, y] = event.payload;
      pointerRef.current = { x, y };
    }).then((stop) => {
      if (disposed) stop();
      else unlisten = stop;
    });
    return () => {
      disposed = true;
      unlisten?.();
    };
  }, []);

  return (
    <div className="companion-robot"
      onPointerEnter={() => { hoveredRef.current = true; }}
      onPointerLeave={() => { hoveredRef.current = false; }}
    >
      <Canvas
        className="companion-robot__canvas"
        camera={{ position: [0, 0, 4.8], fov: 38 }}
        frameloop={visible ? "always" : "never"}
        gl={{ alpha: true, antialias: true }}
        dpr={[1, 2]}
      >
        {/* 环境光压低、点光补立体：金属壳体的明暗主要靠这几盏灯，不依赖 HDR。 */}
        <ambientLight intensity={0.42} />
        <hemisphereLight intensity={0.4} groundColor="#1a1a24" color="#e8eaf0" />
        <pointLight position={[10, 10, 10]} intensity={1} />
        <pointLight position={[-10, -10, -10]} intensity={0.5} color="#001133" />
        <RobotShell mood={mood} pointerRef={pointerRef} hoveredRef={hoveredRef} reducedMotion={reducedMotion} />
      </Canvas>

      {/* 拖动层覆盖整窗；屏幕区单独盖在上面，点它才展开而不是拖走。 */}
      <div className="companion-robot__drag" data-tauri-drag-region aria-hidden />

      <button type="button" className="companion-robot__screen" onClick={onExpand} title={`${mood.state} · 点击展开伙伴工作台`} aria-label={`${mood.state}，展开伙伴工作台`}>
        <span className="sr-only">展开伙伴工作台</span>
      </button>

      <span className="sr-only" role="status">{mood.state}</span>
    </div>
  );
}
