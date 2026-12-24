import * as THREE from "three";
import { toCreasedNormals } from "three/addons/utils/BufferGeometryUtils.js";
import { colorAt, colorRange, type Part } from "./parts";

/** Body axes (x aft, y sideways, z up) in the scene, where y is up. */
export function toScene(vertices: number[]): Float32Array {
  const out = new Float32Array(vertices.length);
  for (let i = 0; i < vertices.length; i += 3) {
    out[i] = vertices[i]!;
    out[i + 1] = vertices[i + 2]!;
    out[i + 2] = -vertices[i + 1]!;
  }
  return out;
}

/** Facets that meet at a smaller angle [deg] belong to one smooth surface. */
const CREASE = 20;

const MIRRORS: Record<"x" | "y" | "z", [number, number, number]> = {
  x: [-1, 1, 1],
  y: [1, 1, -1],
  z: [1, -1, 1],
};

export interface Colors {
  hull: string;
  edge: string;
  muted: string;
}

/** Build the drawable objects of a part, with its mirror image if it is half a model. */
export function buildPart(part: Part, colors: Colors, dimmed: boolean): THREE.Object3D[] {
  let geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(toScene(part.vertices), 3));
  geometry.setIndex(part.triangles);
  if (part.values) {
    const [low, high] = colorRange(part.values);
    const rgb = part.values.flatMap((value) => {
      const [r, g, b] = colorAt((value - low) / (high - low));
      return new THREE.Color().setRGB(r / 255, g / 255, b / 255, THREE.SRGBColorSpace).toArray();
    });
    geometry.setAttribute("color", new THREE.Float32BufferAttribute(rgb, 3));
  } else {
    geometry = toCreasedNormals(geometry, THREE.MathUtils.degToRad(CREASE));
  }
  const surface = {
    side: THREE.DoubleSide,
    polygonOffset: true,
    polygonOffsetFactor: 1,
    polygonOffsetUnits: 1,
  };
  const material = part.values
    ? // Unlit, so that every color matches the legend.
      new THREE.MeshBasicMaterial({ ...surface, vertexColors: true })
    : new THREE.MeshStandardMaterial({
        ...surface,
        color: dimmed ? colors.muted : colors.hull,
        roughness: 0.75,
        metalness: 0.05,
      });
  const wireframe = part.isMesh && !part.values;
  const lines = wireframe ? new THREE.WireframeGeometry(geometry) : new THREE.EdgesGeometry(geometry, CREASE);
  const line = new THREE.LineBasicMaterial({
    color: part.values ? "#000000" : dimmed ? colors.muted : colors.edge,
    transparent: true,
    opacity: wireframe || part.values ? 0.35 : 0.9,
  });
  const objects: THREE.Object3D[] = [new THREE.Mesh(geometry, material), new THREE.LineSegments(lines, line)];
  if (!part.mirror) return objects;
  const half = new THREE.Group().add(...objects);
  const other = half.clone();
  other.scale.set(...MIRRORS[part.mirror]);
  return [half, other];
}
