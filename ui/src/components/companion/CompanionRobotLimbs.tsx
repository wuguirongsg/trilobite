import { useEffect, useMemo, useRef, type MutableRefObject } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { BodyPose } from "./companionBodyMotion";

const SILVER = "#a2a8ad";
const DARK_METAL = "#3b5157";

/** 加厚平板手：自然下垂，末端只保留轻微向内的圆润弧度。 */
function createArmPlate(lower: boolean) {
  const shape = new THREE.Shape();
  if (!lower) {
    // 根部藏进机身底沿，上臂垂直下伸，不再沿两侧外壳包绕。
    shape.moveTo(-0.115, 0.08);
    shape.lineTo(0.115, 0.08);
    shape.lineTo(0.115, -0.29);
    shape.quadraticCurveTo(0.115, -0.32, 0.085, -0.32);
    shape.lineTo(-0.085, -0.32);
    shape.quadraticCurveTo(-0.115, -0.32, -0.115, -0.29);
  } else {
    // 从肘部向下延伸，末端轻收内侧并倒圆，不向上回勾。
    shape.moveTo(-0.115, -0.08);
    shape.lineTo(0.115, -0.08);
    shape.bezierCurveTo(0.115, -0.27, 0.07, -0.43, -0.015, -0.535);
    shape.quadraticCurveTo(-0.055, -0.59, -0.115, -0.585);
    shape.quadraticCurveTo(-0.185, -0.58, -0.18, -0.515);
    shape.bezierCurveTo(-0.17, -0.395, -0.115, -0.28, -0.115, -0.08);
  }
  shape.closePath();
  const geometry = new THREE.ExtrudeGeometry(shape, {
    depth: 0.20, bevelEnabled: true, bevelThickness: 0.018, bevelSize: 0.018,
    bevelSegments: 3, curveSegments: 24, steps: 1,
  });
  geometry.translate(0, 0, -0.10);
  return geometry;
}

function PlateFinish() {
  return <>
    <meshStandardMaterial attach="material-0" color={SILVER} roughness={0.3} metalness={0.75} />
    <meshStandardMaterial attach="material-1" color={DARK_METAL} roughness={0.3} metalness={0.75} />
  </>;
}

function PivotJoint() {
  return <group>
    <mesh rotation={[Math.PI / 2, 0, 0]}>
      <cylinderGeometry args={[0.055, 0.055, 0.36, 24]} />
      <meshStandardMaterial color={DARK_METAL} metalness={0.75} roughness={0.3} />
    </mesh>
    {[-0.15, 0.15].map((z) => <mesh key={z} position={[0, 0, z]} rotation={[Math.PI / 2, 0, 0]}>
      <cylinderGeometry args={[0.15, 0.15, 0.05, 32]} />
      <meshStandardMaterial color={DARK_METAL} roughness={0.3} metalness={0.75} />
    </mesh>)}
    <mesh position={[0, 0, 0.18]}>
      <torusGeometry args={[0.109, 0.015, 12, 32]} />
      <meshStandardMaterial color={DARK_METAL} metalness={0.75} roughness={0.3} />
    </mesh>
    <mesh position={[0, 0, 0.188]} rotation={[Math.PI / 2, 0, 0]}>
      <cylinderGeometry args={[0.048, 0.048, 0.025, 6]} />
      <meshStandardMaterial color={DARK_METAL} metalness={0.75} roughness={0.3} />
    </mesh>
  </group>;
}

interface ArmProps {
  side: number;
  upper: THREE.BufferGeometry;
  lower: THREE.BufferGeometry;
  hoveredRef: MutableRefObject<boolean>;
  sleepingRef: MutableRefObject<boolean>;
  reducedMotion: boolean;
  bodyPoseRef: MutableRefObject<BodyPose>;
}

function MechanicalArm({ side, upper, lower, hoveredRef, sleepingRef, reducedMotion, bodyPoseRef }: ArmProps) {
  const shoulder = useRef<THREE.Group>(null);
  const elbow = useRef<THREE.Group>(null);
  useFrame((_, delta) => {
    // 接近时轻抬内收，离开/睡眠时放松；减少动态模式停在自然下垂。
    const raised = !reducedMotion && !sleepingRef.current && hoveredRef.current;
    const swing = reducedMotion || sleepingRef.current ? 0 : bodyPoseRef.current.arm;
    const step = Math.min(delta, 0.05);
    if (shoulder.current) {
      shoulder.current.rotation.z = THREE.MathUtils.damp(shoulder.current.rotation.z, raised ? -0.10 : 0, 8, step);
      shoulder.current.rotation.x = THREE.MathUtils.damp(shoulder.current.rotation.x, swing * side, 5, step);
    }
    if (elbow.current) {
      elbow.current.rotation.z = THREE.MathUtils.damp(elbow.current.rotation.z, (raised ? -0.52 : 0) - Math.abs(swing) * 0.8, 8, step);
    }
  });
  return <group scale={[side, 1, 1]}>
    <group position={[1.02, -1.13, 0.29]}>
      <PivotJoint />
      <group ref={shoulder} name="companion-shoulder">
        <mesh geometry={upper}><PlateFinish /></mesh>
        <group position={[0, -0.39, 0]}>
          <PivotJoint />
          <group ref={elbow} name="companion-elbow">
            <mesh geometry={lower}><PlateFinish /></mesh>
          </group>
        </group>
      </group>
    </group>
  </group>;
}

function ThrusterFoot() {
  const nozzle = useMemo(() => new THREE.LatheGeometry([
    [0.19, -1.44], [0.20, -1.50], [0.25, -1.63], [0.25, -1.67],
    [0.21, -1.67], [0.20, -1.62], [0.155, -1.50], [0.155, -1.44], [0.19, -1.44],
  ].map(([x, y]) => new THREE.Vector2(x, y)), 40), []);
  useEffect(() => () => nozzle.dispose(), [nozzle]);
  return <group position={[0, 0, 0.18]} scale={[1.35, 1, 1.35]}>
    <mesh position={[0, -1.27, 0]}>
      <cylinderGeometry args={[0.22, 0.22, 0.42, 32]} />
      <meshStandardMaterial color={SILVER} roughness={0.3} metalness={0.75} />
    </mesh>
    {[-1.085, -1.455].map((y) => <mesh key={y} position={[0, y, 0]}>
      <cylinderGeometry args={[0.235, 0.235, 0.055, 32]} />
      <meshStandardMaterial color={DARK_METAL} metalness={0.75} roughness={0.3} />
    </mesh>)}
    {[-0.13, 0, 0.13].map((x) => <mesh key={x} position={[x, -1.28, 0.219]}>
      <boxGeometry args={[0.025, 0.20, 0.012]} />
      <meshStandardMaterial color={DARK_METAL} metalness={0.75} roughness={0.3} />
    </mesh>)}
    <mesh geometry={nozzle}>
      <meshStandardMaterial color={DARK_METAL} metalness={0.75} roughness={0.3} side={THREE.DoubleSide} />
    </mesh>
    <mesh position={[0, -1.643, 0]} rotation={[Math.PI / 2, 0, 0]}>
      <torusGeometry args={[0.17, 0.018, 12, 40]} />
      <meshBasicMaterial color="#6ceaff" toneMapped={false} />
    </mesh>
    <ExhaustPlume />
  </group>;
}

const PLUME_VERTEX = `
  varying vec2 vUv; varying vec3 vNormal; varying vec3 vView;
  void main() {
    vUv = uv;
    vec4 view = modelViewMatrix * vec4(position, 1.0);
    vView = -view.xyz;
    vNormal = normalize(normalMatrix * normal);
    gl_Position = projectionMatrix * view;
  }
`;
const PLUME_FRAGMENT = `
  uniform float uOpacity;
  varying vec2 vUv; varying vec3 vNormal; varying vec3 vView;
  void main() {
    float face = abs(dot(normalize(vNormal), normalize(vView)));
    float alpha = uOpacity * pow(vUv.y, 1.25) * pow(face, 1.7);
    vec3 color = mix(vec3(0.02, 0.40, 1.0), vec3(0.50, 0.96, 1.0), pow(vUv.y, 1.5));
    gl_FragColor = vec4(color, alpha);
    #include <colorspace_fragment>
  }
`;

function ExhaustPlume() {
  return <group>
    <mesh position={[0, -1.93, 0]}>
      <cylinderGeometry args={[0.17, 0.27, 0.53, 40, 1, true]} />
      <shaderMaterial uniforms={{ uOpacity: { value: 0.18 } }} vertexShader={PLUME_VERTEX}
        fragmentShader={PLUME_FRAGMENT} transparent depthWrite={false} side={THREE.DoubleSide} toneMapped={false} />
    </mesh>
    <mesh position={[0, -1.86, 0]}>
      <cylinderGeometry args={[0.10, 0.035, 0.40, 32, 1, true]} />
      <shaderMaterial uniforms={{ uOpacity: { value: 0.65 } }} vertexShader={PLUME_VERTEX}
        fragmentShader={PLUME_FRAGMENT} transparent depthWrite={false} side={THREE.DoubleSide} toneMapped={false} />
    </mesh>
  </group>;
}

export default function CompanionRobotLimbs(props: Pick<ArmProps, "hoveredRef" | "sleepingRef" | "reducedMotion" | "bodyPoseRef">) {
  const parts = useMemo(() => ({ upper: createArmPlate(false), lower: createArmPlate(true) }), []);
  useEffect(() => () => { parts.upper.dispose(); parts.lower.dispose(); }, [parts]);
  return <group>
    {[1, -1].map((side) => <MechanicalArm key={side} side={side} {...parts} {...props} />)}
    <ThrusterFoot />
  </group>;
}
