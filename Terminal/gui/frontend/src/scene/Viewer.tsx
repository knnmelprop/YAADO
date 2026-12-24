import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { formatNumber } from "../format";
import { ACCENT, usePalette } from "../theme";
import { buildPart } from "./geometry";
import type { Part } from "./parts";

export interface ViewerProps {
  label: string;
  parts: Part[];
  /** Name of the part to stress; the others are drawn in gray. */
  highlight?: string | null;
  /** Distance of the center of gravity from the nose. */
  cg?: number | null;
}

interface Stage {
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  draw: () => void;
}

/** Direction from the vehicle to the camera at the start: from the front quarter. */
const START = new THREE.Vector3(-0.42, 0.34, 1).normalize();

/** 3D view of a vehicle or a mesh. Drag turns it; the wheel zooms once it has the focus. */
export default function Viewer({ label, parts, highlight, cg }: ViewerProps) {
  const box = useRef<HTMLDivElement>(null);
  const stage = useRef<Stage | null>(null);
  const fitted = useRef("");
  const [failed, setFailed] = useState(false);
  const palette = usePalette();

  useEffect(() => {
    const element = box.current!;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      setFailed(true);
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    element.append(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(24, 1, 0.01, 1000);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableZoom = false;
    scene.add(new THREE.HemisphereLight(0xffffff, 0x777788, 1.6), camera);
    const lamp = new THREE.DirectionalLight(0xffffff, 1.9);
    lamp.position.set(-2, 3, 2);
    camera.add(lamp);

    // Draw only when something changed: an idle page must not keep the GPU busy.
    let pending = 0;
    const draw = () => {
      pending ||= requestAnimationFrame(() => {
        pending = 0;
        renderer.render(scene, camera);
      });
    };
    controls.addEventListener("change", draw);
    const resize = new ResizeObserver(() => {
      const { clientWidth: width, clientHeight: height } = element;
      if (!width || !height) return;
      renderer.setSize(width, height);
      camera.aspect = width / height;
      if (stage.current) fit(stage.current, false);
      draw();
    });
    resize.observe(element);
    const focus = () => (controls.enableZoom = true);
    const blur = () => (controls.enableZoom = false);
    element.addEventListener("focus", focus);
    element.addEventListener("blur", blur);
    stage.current = { scene, camera, controls, draw };

    return () => {
      stage.current = null;
      fitted.current = "";
      cancelAnimationFrame(pending);
      resize.disconnect();
      element.removeEventListener("focus", focus);
      element.removeEventListener("blur", blur);
      controls.dispose();
      scene.traverse(release);
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, []);

  useEffect(() => {
    const current = stage.current;
    if (!current) return;
    const model = new THREE.Group();
    model.name = "model";
    const colors = { hull: palette.hull, edge: ACCENT, muted: palette.track };
    for (const part of parts) {
      const dimmed = Boolean(highlight) && part.name !== highlight;
      model.add(...buildPart(part, colors, dimmed));
    }
    const old = current.scene.getObjectByName("model");
    old?.traverse(release);
    old?.removeFromParent();
    current.scene.add(model);

    const size = new THREE.Box3().setFromObject(model).getSize(new THREE.Vector3());
    if (cg !== null && cg !== undefined && parts.length > 0) model.add(cgMarker(cg, size, palette.focus));
    // Keep the user's view while editing, unless the size changed a lot.
    const key = parts.length > 0 ? size.toArray().map((edge) => Math.round(Math.log2(edge + 1e-3) * 4)).join() : "";
    fit(current, key !== fitted.current);
    fitted.current = key;
    current.draw();
  }, [parts, highlight, cg, palette]);

  if (failed) return <p className="viewer empty">This browser cannot draw in 3D (WebGL is off).</p>;
  return (
    <div className="viewer">
      <div ref={box} className="canvas" role="img" aria-label={label} tabIndex={0} />
      {cg !== null && cg !== undefined && (
        <p className="viewer-note">
          <span aria-hidden="true" /> Center of gravity, {formatNumber(cg)} m from the nose
        </p>
      )}
      <button type="button" className="link viewer-reset" onClick={() => stage.current && reset(stage.current)}>
        Reset view
      </button>
    </div>
  );
}

function reset(stage: Stage): void {
  fit(stage, true);
  stage.draw();
}

/** Place the camera so that the model fills the view, from the start direction if `turn`. */
function fit({ scene, camera, controls }: Stage, turn: boolean): void {
  const model = scene.getObjectByName("model");
  if (!model || model.children.length === 0) return;
  const box = new THREE.Box3().setFromObject(model);
  const center = box.getCenter(new THREE.Vector3());
  const direction = turn ? START.clone() : camera.position.clone().sub(controls.target).normalize();
  controls.target.copy(center);
  camera.position.copy(center).add(direction);
  camera.lookAt(center);
  camera.updateMatrixWorld();

  // The distance at which every corner of the box is inside the view.
  const slopeY = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
  const slopeX = slopeY * camera.aspect;
  const toView = camera.matrixWorld.clone().setPosition(0, 0, 0).invert();
  let distance = 0;
  for (let i = 0; i < 8; i += 1) {
    const corner = new THREE.Vector3(
      i & 1 ? box.max.x : box.min.x,
      i & 2 ? box.max.y : box.min.y,
      i & 4 ? box.max.z : box.min.z,
    )
      .sub(center)
      .applyMatrix4(toView);
    distance = Math.max(distance, corner.z + Math.max(Math.abs(corner.x) / slopeX, Math.abs(corner.y) / slopeY));
  }
  distance *= 1.04;
  camera.position.copy(center).addScaledVector(direction, distance);
  camera.near = distance / 100;
  camera.far = distance * 20;
  camera.updateProjectionMatrix();
  controls.minDistance = distance / 12;
  controls.maxDistance = distance * 4;
  controls.update();
}

/** Marker on the axis that shows through the body. */
function cgMarker(cg: number, size: THREE.Vector3, color: string): THREE.Object3D {
  const radius = Math.max(size.y, size.z) * 0.045;
  const material = new THREE.MeshBasicMaterial({ color, depthTest: false, transparent: true });
  const marker = new THREE.Mesh(new THREE.OctahedronGeometry(radius), material);
  marker.position.set(cg, 0, 0);
  marker.renderOrder = 1;
  return marker;
}

function release(object: THREE.Object3D): void {
  if (object instanceof THREE.Mesh || object instanceof THREE.LineSegments) {
    object.geometry.dispose();
    (object.material as THREE.Material).dispose();
  }
}
