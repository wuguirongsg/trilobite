import { Canvas, useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { getCompanionDesire, type CompanionDesire } from "./companionMessagesClient";
import { describeRobotMood, type RobotEmotion, type RobotMood } from "./companionStatusText";
import "./companionRobot.css";

/**
 * 桌面小挂件（REQ-152）。
 *
 * 分工：外壳交给 three 画立体感（金属机身、屏幕凹槽、发光 LED、底部旋钮），
 * 屏幕内容画在一张 CanvasTexture 上贴到屏幕面。之所以不把文字交给 DOM 叠层：
 * 机身有呼吸浮动与轻微摆动，DOM 层不跟随就会错位 1~2px；贴图跟着几何体走，
 * 永远不会错。中文用 canvas 2D 以 3 倍超采样绘制，176px 窗口里也不会发虚。
 */
const SCREEN_WIDTH = 148;
const SCREEN_HEIGHT = 104;
const TEXTURE_SCALE = 3;
/** 跑马灯速度（纹理像素/秒）。按 3 倍超采样换算约每秒 5 个汉字，读得清又不拖。 */
const MARQUEE_SPEED = 130;
const BLINK_PERIOD = 3.6;

interface ScreenSurface {
  canvas: HTMLCanvasElement;
  texture: THREE.CanvasTexture;
}

function createScreenSurface(): ScreenSurface {
  const canvas = document.createElement("canvas");
  canvas.width = SCREEN_WIDTH * TEXTURE_SCALE;
  canvas.height = SCREEN_HEIGHT * TEXTURE_SCALE;
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 4;
  return { canvas, texture };
}

const FONT_FAMILY = '-apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", sans-serif';

function paintEye(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  radius: number,
  tone: string,
  shape: "round" | "happy" | "sad" | "angry" | "flat",
  side: -1 | 1,
) {
  ctx.strokeStyle = tone;
  ctx.fillStyle = tone;
  ctx.lineWidth = 5;
  ctx.lineCap = "round";
  switch (shape) {
    case "round":
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fill();
      break;
    case "happy":
      ctx.beginPath();
      ctx.arc(x, y + radius * 0.42, radius, Math.PI * 1.16, Math.PI * 1.84);
      ctx.stroke();
      break;
    case "sad":
      ctx.beginPath();
      ctx.arc(x, y - radius * 0.42, radius, Math.PI * 0.16, Math.PI * 0.84);
      ctx.stroke();
      break;
    case "angry":
      ctx.beginPath();
      ctx.moveTo(x - radius * side, y - radius * 0.55);
      ctx.lineTo(x + radius * side, y + radius * 0.2);
      ctx.stroke();
      break;
    case "flat":
      ctx.beginPath();
      ctx.moveTo(x - radius, y);
      ctx.lineTo(x + radius, y);
      ctx.stroke();
      break;
  }
}

/** 表情：与参考项目同一套语义，用 canvas 路径重画，保证 176px 下依然认得出来。 */
function paintFace(
  ctx: CanvasRenderingContext2D,
  emotion: RobotEmotion,
  cx: number,
  cy: number,
  tone: string,
  elapsed: number,
) {
  const gap = 46;
  const radius = 15;
  const leftX = cx - gap;
  const rightX = cx + gap;
  const blinkCycle = elapsed % BLINK_PERIOD;
  const blinking = blinkCycle > BLINK_PERIOD - 0.16 && emotion !== "sleep";

  ctx.save();

  if (emotion === "loading") {
    // 两眼各有一圈转动的弧：表示在等 A 或取数据。
    for (const [index, x] of [leftX, rightX].entries()) {
      ctx.strokeStyle = tone;
      ctx.lineWidth = 4;
      const start = elapsed * 3 + index * Math.PI;
      ctx.beginPath();
      ctx.arc(x, cy, radius + 2, start, start + Math.PI * 1.1);
      ctx.stroke();
      ctx.fillStyle = tone;
      ctx.beginPath();
      ctx.arc(x, cy, 4.5, 0, Math.PI * 2);
      ctx.fill();
    }
  } else if (emotion === "burning") {
    // 火焰眼 + 张嘴：正在推进。
    for (const x of [leftX, rightX]) {
      ctx.fillStyle = tone;
      ctx.beginPath();
      ctx.moveTo(x, cy - radius * 1.5);
      ctx.quadraticCurveTo(x + radius, cy - radius * 0.2, x, cy + radius * 0.9);
      ctx.quadraticCurveTo(x - radius, cy - radius * 0.2, x, cy - radius * 1.5);
      ctx.fill();
    }
    ctx.fillStyle = "rgba(255, 190, 120, 0.9)";
    ctx.beginPath();
    ctx.ellipse(cx, cy + radius * 2.1, radius * 0.62, radius * 0.5, 0, 0, Math.PI * 2);
    ctx.fill();
  } else if (emotion === "surprised") {
    paintEye(ctx, leftX, cy, radius + 3, tone, blinking ? "flat" : "round", -1);
    paintEye(ctx, rightX, cy, radius + 3, tone, blinking ? "flat" : "round", 1);
    ctx.strokeStyle = tone;
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.arc(cx, cy + radius * 2.1, radius * 0.42, 0, Math.PI * 2);
    ctx.stroke();
  } else if (emotion === "happy") {
    paintEye(ctx, leftX, cy, radius, tone, blinking ? "flat" : "happy", -1);
    paintEye(ctx, rightX, cy, radius, tone, blinking ? "flat" : "happy", 1);
    ctx.strokeStyle = tone;
    ctx.lineWidth = 5;
    ctx.beginPath();
    ctx.arc(cx, cy + radius * 1.25, radius * 1.05, Math.PI * 1.12, Math.PI * 1.88);
    ctx.stroke();
  } else if (emotion === "sleep") {
    paintEye(ctx, leftX, cy, radius, tone, "flat", -1);
    paintEye(ctx, rightX, cy, radius, tone, "flat", 1);
    ctx.strokeStyle = tone;
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.arc(cx, cy + radius * 2.1, radius * 0.34, 0, Math.PI * 2);
    ctx.stroke();
    // 慢慢飘起的 z，缺了它闭眼会像"关机"而不是"睡着"。
    const drift = (elapsed % 2.4) / 2.4;
    ctx.globalAlpha = 1 - drift;
    ctx.fillStyle = tone;
    ctx.font = `700 ${Math.round(20 + drift * 8)}px ${FONT_FAMILY}`;
    ctx.fillText("z", rightX + radius * 1.6, cy - radius * 1.8 - drift * 18);
    ctx.globalAlpha = 1;
  } else if (emotion === "confused") {
    paintEye(ctx, leftX, cy, radius, tone, blinking ? "flat" : "round", -1);
    paintEye(ctx, rightX, cy - 4, radius * 0.62, tone, "round", 1);
    ctx.strokeStyle = tone;
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(cx - 22, cy + radius * 2.1);
    ctx.quadraticCurveTo(cx - 11, cy + radius * 1.5, cx, cy + radius * 2.2);
    ctx.quadraticCurveTo(cx + 11, cy + radius * 2.9, cx + 22, cy + radius * 2.1);
    ctx.stroke();
  } else if (emotion === "jiong") {
    paintEye(ctx, leftX, cy, radius, tone, "sad", -1);
    paintEye(ctx, rightX, cy, radius, tone, "sad", 1);
    ctx.strokeStyle = tone;
    ctx.lineWidth = 3.5;
    ctx.strokeRect(cx - 15, cy + radius * 1.5, 30, 16);
  } else if (emotion === "angry") {
    paintEye(ctx, leftX, cy, radius, tone, "angry", -1);
    paintEye(ctx, rightX, cy, radius, tone, "angry", 1);
    ctx.strokeStyle = tone;
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.arc(cx, cy + radius * 2.9, radius * 0.9, Math.PI * 1.15, Math.PI * 1.85);
    ctx.stroke();
  } else {
    // idle：安静待机，眼睛会偶尔眨一下。
    paintEye(ctx, leftX, cy, radius, tone, blinking ? "flat" : "round", -1);
    paintEye(ctx, rightX, cy, radius, tone, blinking ? "flat" : "round", 1);
    ctx.strokeStyle = tone;
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(cx - 13, cy + radius * 2.2);
    ctx.lineTo(cx + 13, cy + radius * 2.2);
    ctx.stroke();
  }

  ctx.restore();
}

function paintScreen(surface: ScreenSurface, mood: RobotMood, elapsed: number, scroll: number) {
  const ctx = surface.canvas.getContext("2d");
  if (!ctx) return;
  const { width: w, height: h } = surface.canvas;
  const tone = mood.attention ? "#ffb454" : "#63f0c8";

  const background = ctx.createLinearGradient(0, 0, 0, h);
  background.addColorStop(0, "#07110f");
  background.addColorStop(1, "#0e1b1d");
  ctx.fillStyle = background;
  ctx.fillRect(0, 0, w, h);

  // CRT 扫描线：只加一点点，屏幕才有"玻璃后面"的质感而不是一块纯色板。
  ctx.fillStyle = "rgba(120, 255, 214, 0.035)";
  for (let y = 0; y < h; y += 4) ctx.fillRect(0, y, w, 1);

  paintFace(ctx, mood.emotion, w / 2, 96, tone, elapsed);

  ctx.strokeStyle = "rgba(120, 255, 214, 0.2)";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(28, 226);
  ctx.lineTo(w - 28, 226);
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.textBaseline = "alphabetic";
  ctx.fillStyle = tone;
  ctx.font = `600 32px ${FONT_FAMILY}`;
  ctx.fillText(mood.state, w / 2, 210);

  // 跑马灯：整段文案循环左移，第二份接在后面保证无缝。
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 236, w, 62);
  ctx.clip();
  // 28px / 3 倍超采样 ≈ 屏幕上的 9.3px，一行约 15 个汉字，再小就不好认了。
  ctx.font = `500 28px ${FONT_FAMILY}`;
  ctx.textAlign = "left";
  ctx.fillStyle = "rgba(198, 255, 240, 0.86)";
  const text = `${mood.marquee}　　`;
  const textWidth = ctx.measureText(text).width;
  const span = textWidth + 48;
  const offset = span > 0 ? scroll % span : 0;
  ctx.fillText(text, w - offset, 279);
  ctx.fillText(text, w - offset + span, 279);
  ctx.restore();

  surface.texture.needsUpdate = true;
}

function ScreenSurfaceMesh({ mood }: { mood: RobotMood }) {
  const surface = useMemo(createScreenSurface, []);
  const scrollRef = useRef(0);
  const paintedAtRef = useRef(-1);

  useEffect(() => () => surface.texture.dispose(), [surface]);

  useFrame((state, delta) => {
    const elapsed = state.clock.elapsedTime;
    scrollRef.current += delta * MARQUEE_SPEED;
    // 跑马灯 30fps 就够顺，没必要让文字绘制吃满 60 帧。
    if (elapsed - paintedAtRef.current < 1 / 30) return;
    paintedAtRef.current = elapsed;
    paintScreen(surface, mood, elapsed, scrollRef.current);
  });

  return (
    <mesh position={[0, 6, 19.6]}>
      <planeGeometry args={[SCREEN_WIDTH, SCREEN_HEIGHT]} />
      <meshStandardMaterial
        map={surface.texture}
        emissiveMap={surface.texture}
        emissive="#ffffff"
        emissiveIntensity={0.92}
        roughness={0.28}
        metalness={0.04}
        toneMapped={false}
      />
    </mesh>
  );
}

function RobotBody({ mood }: { mood: RobotMood }) {
  const groupRef = useRef<THREE.Group>(null);
  const ledRef = useRef<THREE.MeshBasicMaterial>(null);

  /**
   * 圆角盒几何体逐个复用：RoundedBoxGeometry 不是 r3f 内置图元，
   * 用 JSX 标签需要全局 extend，改成传实例更干净，也方便统一 dispose。
   */
  const geometry = useMemo(
    () => ({
      body: new RoundedBoxGeometry(174, 150, 26, 4, 20),
      panel: new RoundedBoxGeometry(166, 142, 6, 3, 18),
      socket: new RoundedBoxGeometry(156, 112, 5, 3, 12),
      led: new RoundedBoxGeometry(56, 3.4, 2, 2, 1.4),
    }),
    [],
  );

  useEffect(
    () => () => {
      Object.values(geometry).forEach((item) => item.dispose());
    },
    [geometry],
  );

  useFrame((state) => {
    const elapsed = state.clock.elapsedTime;
    if (groupRef.current) {
      groupRef.current.position.y = Math.sin(elapsed * 1.1) * 1.3;
      groupRef.current.rotation.z = Math.sin(elapsed * 0.7) * 0.006;
    }
    if (ledRef.current) {
      const pulse = 0.55 + 0.45 * Math.sin(elapsed * (mood.attention ? 6.5 : 2.2));
      ledRef.current.opacity = mood.attention ? pulse : 0.35 + pulse * 0.4;
      ledRef.current.color.set(mood.attention ? "#ffb454" : "#63f0c8");
    }
  });

  return (
    <group ref={groupRef}>
      {/* 机身：略小于窗口，四角透出的窗口底色自然形成一圈暗边。 */}
      <mesh geometry={geometry.body}>
        <meshStandardMaterial color="#242c37" metalness={0.62} roughness={0.38} />
      </mesh>
      {/* 前面板：比机身再小一圈、略微前凸，做出电视机外壳的层次。 */}
      <mesh geometry={geometry.panel} position={[0, 0, 13.4]}>
        <meshStandardMaterial color="#2c3542" metalness={0.7} roughness={0.3} />
      </mesh>
      {/* 屏幕凹槽：深色内嵌，让屏幕看起来陷进机身里。 */}
      <mesh geometry={geometry.socket} position={[0, 6, 17]}>
        <meshStandardMaterial color="#0a0e13" metalness={0.2} roughness={0.85} />
      </mesh>
      <ScreenSurfaceMesh mood={mood} />

      {/* 额头 LED 呼吸条。 */}
      <mesh geometry={geometry.led} position={[0, 68, 17.4]}>
        <meshBasicMaterial ref={ledRef} color="#63f0c8" transparent opacity={0.7} toneMapped={false} />
      </mesh>

      {/* 下巴：两个旋钮 + 一颗电源指示灯，是"小电视"最容易被认出来的细节。 */}
      {[-64, -50].map((x) => (
        <mesh key={x} position={[x, -64, 17]} rotation={[Math.PI / 2, 0, 0]}>
          <cylinderGeometry args={[5, 5, 3, 24]} />
          <meshStandardMaterial color="#3b4553" metalness={0.85} roughness={0.25} />
        </mesh>
      ))}
      <mesh position={[64, -64, 17]}>
        <cylinderGeometry args={[3.2, 3.2, 2.4, 20]} />
        <meshBasicMaterial color={mood.attention ? "#ffb454" : "#63f0c8"} toneMapped={false} />
      </mesh>
    </group>
  );
}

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
    // 挂件常驻，轮询放慢到 3s：状态词变化本来就不需要秒级同步。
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

  return (
    <div className="companion-robot">
      <Canvas
        orthographic
        camera={{ zoom: 1, position: [0, 0, 200], near: 0.1, far: 1000 }}
        dpr={[1, 2]}
        gl={{ antialias: true, alpha: true }}
      >
        <ambientLight intensity={0.78} />
        <directionalLight position={[-90, 140, 180]} intensity={1.85} />
        <directionalLight position={[130, -110, 120]} intensity={0.45} />
        {/* 屏幕前方的点光：给机身正面染一层屏幕的冷色反光。 */}
        <pointLight position={[0, 6, 90]} color="#63f0c8" intensity={9} distance={220} decay={2} />
        <RobotBody mood={mood} />
      </Canvas>

      {/* 拖动层：整个机身都能拖，屏幕单独让出来给点击。 */}
      <div className="companion-robot__drag" data-tauri-drag-region aria-hidden />

      <button
        type="button"
        className="companion-robot__screen"
        onClick={onExpand}
        title="展开伙伴工作台"
      >
        <span className="companion-robot__hint">展开工作台</span>
      </button>
    </div>
  );
}
