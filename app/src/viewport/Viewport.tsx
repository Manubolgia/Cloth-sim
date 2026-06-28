// 3D viewport (PLAN Phase 3): avatar + settled garment, heatmap shading,
// orbit camera, playback of the streamed drape, penetration highlight.

import { useMemo, useRef } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import { OrbitControls, Grid } from '@react-three/drei';
import * as THREE from 'three';
import { useStore } from '../state/store';
import { rampColor } from './colors';

export function Viewport() {
  return (
    <Canvas camera={{ position: [0.9, 1.0, 1.4], fov: 45 }} className="viewport">
      <color attach="background" args={['#15171c']} />
      <ambientLight intensity={0.7} />
      <directionalLight position={[2, 4, 3]} intensity={1.1} />
      <directionalLight position={[-2, 1, -2]} intensity={0.4} />
      <group rotation={[-Math.PI / 2, 0, 0]}>
        <AvatarMesh />
        <GarmentMesh />
      </group>
      <Grid args={[4, 4]} cellColor="#333" sectionColor="#444" position={[0, 0, 0]} />
      <OrbitControls makeDefault target={[0, 0.6, 0]} />
    </Canvas>
  );
}

function AvatarMesh() {
  const avatar = useStore((s) => s.avatar);
  const geom = useMemo(() => {
    if (!avatar) return null;
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(avatar.verts.flat(), 3));
    g.setIndex(avatar.faces.flat());
    g.computeVertexNormals();
    return g;
  }, [avatar]);

  if (!geom) {
    // placeholder body so you can iterate before importing a scan
    return (
      <mesh position={[0, 0, 0.85]}>
        <capsuleGeometry args={[0.16, 1.0, 8, 16]} />
        <meshStandardMaterial color="#5a6270" transparent opacity={0.55} />
      </mesh>
    );
  }
  return (
    <mesh geometry={geom}>
      <meshStandardMaterial color="#6b7280" transparent opacity={0.6} flatShading />
    </mesh>
  );
}

function GarmentMesh() {
  const output = useStore((s) => s.output);
  const live = useStore((s) => s.liveFrame);
  const heatmap = useStore((s) => s.heatmap);
  const simStatus = useStore((s) => s.simStatus);

  // playback: prefer streamed live frame while running, settled result when done
  const verts = simStatus === 'running' && live ? live : output?.vertices ?? null;
  const faces = output?.faces ?? null;

  const meshRef = useRef<THREE.Mesh>(null);

  const geom = useMemo(() => {
    if (!verts || !faces) return null;
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(verts.flat(), 3));
    g.setIndex(faces.flat());

    // per-vertex colour from the active heatmap
    const N = verts.length;
    const colors = new Float32Array(N * 3);
    const field =
      heatmap === 'strain'
        ? output?.strain
        : heatmap === 'clearance'
        ? output?.clearance
        : output?.penetration;
    for (let i = 0; i < N; i++) {
      const [r, gg, b] = field ? rampColor(heatmap, field[i]) : [0.7, 0.7, 0.75];
      colors[i * 3] = r;
      colors[i * 3 + 1] = gg;
      colors[i * 3 + 2] = b;
    }
    g.setAttribute('color', new THREE.BufferAttribute(colors, 3));
    g.computeVertexNormals();
    return g;
  }, [verts, faces, heatmap, output]);

  // gentle pulse so a live-updating drape reads as "settling"
  useFrame(() => {
    if (meshRef.current && simStatus === 'running') {
      const m = meshRef.current.material as THREE.MeshStandardMaterial;
      m.emissiveIntensity = 0.15 + 0.1 * Math.sin(performance.now() / 200);
    }
  });

  if (!geom) return null;
  return (
    <mesh ref={meshRef} geometry={geom}>
      <meshStandardMaterial vertexColors side={THREE.DoubleSide} emissive="#202020" roughness={0.8} />
    </mesh>
  );
}
