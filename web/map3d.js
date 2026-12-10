import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

// One line mesh for the instrument graduations, independent of graph edges.
function makeDial() {
  const vertices = [];
  const point = (radius, angle) => [radius * Math.cos(angle), -3, radius * Math.sin(angle)];
  for (let i = 0; i < 180; i++) {
    const angle = i * Math.PI / 90;
    const next = (i + 1) * Math.PI / 90;
    for (const radius of [7.7, 8.25]) vertices.push(...point(radius, angle), ...point(radius, next));
    vertices.push(...point(i % 5 === 0 ? 7.76 : 8.02, angle), ...point(8.22, angle));
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(vertices, 3));
  return new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({
    color: 0xc7b78b, transparent: true, opacity: .43, depthWrite: false
  }));
}

export function mount(host, { entries, edges }, view) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.setClearColor(0x000000, 0);
  host.classList.add("orbit-scene");
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(46, 1, 0.1, 350);
  host.append(renderer.domElement);
  const controls = new OrbitControls(camera, renderer.domElement);
  const radius = 10;
  controls.minDistance = 2;
  controls.maxDistance = 140;
  const reset = () => {
    camera.position.set(radius * .18, radius * 1.58, radius * 1.22);
    controls.target.set(0, 0, 0);
    controls.update();
  };
  controls.enablePan = false;
  const baseDistance = Math.hypot(radius * .18, radius * 1.58, radius * 1.22);
  controls.minDistance = baseDistance / 2.6;
  controls.maxDistance = baseDistance / .65;
  const applyView = () => {
    camera.position.sub(controls.target).setLength(baseDistance / view.scale).add(controls.target);
    controls.update();
  };
  reset();
  applyView();
  const syncZoom = () => { view.scale = baseDistance / camera.position.distanceTo(controls.target); };
  controls.addEventListener("change", syncZoom);
  scene.add(new THREE.HemisphereLight(0xfff8e8, 0xa3b9ad, 1.75));
  const light = new THREE.DirectionalLight(0xfff6e1, 2.35);
  light.position.set(-8, 15, 7);
  scene.add(light);
  const dial = makeDial();
  scene.add(dial);
  const grain = new THREE.TextureLoader().load("/assets/walnut.jpg");
  const rim = new THREE.DirectionalLight(0xffe2a8, 1.5);
  rim.position.set(5, 1, -8);
  scene.add(rim);
  const geometry = new THREE.SphereGeometry(1, 32, 20);
  const points = [];
  const positions = new Map();
  const labels = [];
  const collar = new THREE.TorusGeometry(.85, .048, 8, 48);
  const brass = new THREE.MeshStandardMaterial({ color: 0xbc9658, metalness: .48, roughness: .32 });
  for (const entry of entries) {
    const material = new THREE.MeshStandardMaterial({
      color: new THREE.Color(entry.color).lerp(new THREE.Color(0x815635), .32),
      bumpMap: grain, bumpScale: .075,
      roughness: .43, opacity: entry.matches === 0 ? .35 : 1, transparent: entry.matches === 0
    });
    const point = new THREE.Group();
    const bead = new THREE.Mesh(geometry, material);
    bead.scale.setScalar(.78);
    bead.userData.open = entry.open;
    point.add(bead);
    const hoop = new THREE.Mesh(collar, brass);
    hoop.rotation.set(1.08, .32, 0);
    hoop.userData.open = entry.open;
    point.add(hoop);
    if (entry.count > 1) {
      const meridian = hoop.clone();
      meridian.rotation.set(.14, -.63, .12);
      meridian.scale.setScalar(1.1);
      meridian.userData.open = entry.open;
      point.add(meridian);
    }
    point.scale.setScalar(Math.min(1.3, .82 + Math.sqrt(entry.count) * .1));
    point.position.set(entry.x * 9, entry.z * 11, entry.y * 8);
    positions.set(entry.key, point.position);
    scene.add(point);
    points.push(point);
    const label = document.createElement("button");
    label.type = "button";
    const name = document.createElement("strong");
    name.textContent = entry.label;
    label.append(name);
    if (entry.count > 1) {
      const count = document.createElement("span");
      count.textContent = `자료 ${entry.count}개`;
      label.append(count);
    }
    label.onclick = entry.open;
    if (entry.detail) {
      const info = document.createElement("span");
      info.textContent = entry.detail;
      label.append(info);
    }
    label.title = [entry.label, entry.detail].filter(Boolean).join(" · ");
    label.className = "scene-label";
    label.style.setProperty("--cloud", entry.color);
    host.append(label);
    labels.push(label);
  }
  const links = edges.map(({a, b}) => {
    const start = positions.get(a.key);
    const end = positions.get(b.key);
    const direction = end.clone().sub(start);
    const line = new THREE.Mesh(
      new THREE.CylinderGeometry(.034, .034, direction.length(), 8),
      new THREE.MeshStandardMaterial({ color: 0xd5ad65, metalness: .4, roughness: .35, transparent: true, opacity: .8 })
    );
    line.position.copy(start).lerp(end, .5);
    line.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.normalize());
    scene.add(line);
    return { a, b, line };
  });
  const highlight = (key) => {
    for (const { a, b, line } of links) line.material.opacity = !key ? .8 : (a.key === key || b.key === key ? .95 : .15);
    labels.forEach((label, index) => label.setAttribute("aria-pressed", String(entries[index].key === key)));
  };
  const focus = (key) => {
    const target = positions.get(key);
    if (!target) return;
    const offset = camera.position.clone().sub(controls.target).setLength(baseDistance / Math.max(1.35, view.scale));
    controls.target.copy(target);
    camera.position.copy(target).add(offset);
    controls.update();
  };
  const resize = () => {
    const width = host.clientWidth;
    const height = host.clientHeight;
    camera.aspect = width / height;
    camera.zoom = Math.min(1, camera.aspect / .95);
    camera.updateProjectionMatrix();
    renderer.setSize(width, height);
  };
  resize();
  const observer = new ResizeObserver(resize);
  observer.observe(host);
  const pointer = new THREE.Vector2();
  const ray = new THREE.Raycaster();
  let down;
  renderer.domElement.onpointerdown = (event) => { down = [event.clientX, event.clientY]; };
  renderer.domElement.onpointerup = (event) => {
    if (!down || Math.hypot(event.clientX - down[0], event.clientY - down[1]) > 6) return;
    const rect = renderer.domElement.getBoundingClientRect();
    pointer.set((event.clientX - rect.left) / rect.width * 2 - 1, -(event.clientY - rect.top) / rect.height * 2 + 1);
    ray.setFromCamera(pointer, camera);
    ray.intersectObjects(points, true)[0]?.object.userData.open();
  };
  const v = new THREE.Vector3();
  renderer.setAnimationLoop(() => {
    renderer.render(scene, camera);
    for (const [index, point] of points.entries()) {
      v.copy(point.position);
      v.y += point.scale.y + .15;
      v.project(camera);
      const label = labels[index];
      label.hidden = (entries.length > 35 && index >= 20) || Math.abs(v.x) > .94 || Math.abs(v.y) > .9 || Math.abs(v.z) > 1;
      if (!label.hidden) {
        label.style.left = `${(v.x + 1) * .5 * host.clientWidth}px`;
        label.style.top = `${(1 - v.y) * .5 * renderer.domElement.clientHeight}px`;
      }
    }
  });
  return { reset, applyView, highlight, focus, dispose() {
    renderer.setAnimationLoop(null);
    observer.disconnect();
    controls.dispose();
    grain.dispose();
    dial.geometry.dispose();
    dial.material.dispose();
    geometry.dispose();
    collar.dispose();
    brass.dispose();
    for (const { line } of links) {
      line.geometry.dispose();
      line.material.dispose();
    }
    host.classList.remove("orbit-scene");
    points.forEach((point) => point.children[0].material.dispose());
    renderer.dispose();
  } };
}
