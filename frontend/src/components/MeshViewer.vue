<template>
  <div class="viewer-wrapper">
    <aside v-if="models.length" class="model-tree"><strong>模型树</strong><label v-for="model in models" :key="model.id" class="model-row"><input v-model="model.visible" type="checkbox" @change="syncModels"><span>{{ model.name || model.id }}</span><input v-model="model.color" type="color" @input="syncModels"><input v-model.number="model.opacity" type="range" min=".05" max="1" step=".05" @input="syncModels"></label></aside>
    <div ref="container" class="mesh-viewer" />
    <div v-if="status" class="viewer-status">{{ status }}</div>
  </div>
</template>
<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
const props = defineProps({ models: { type: Array, default: () => [] }, src: { type: String, default: '' }, centerline: { type: Object, default: null }, opacity: { type: Number, default: 1 }, wireframe: { type: Boolean, default: false } })
const emit = defineEmits(['error', 'update:models']); const container = ref(null); const status = ref(''); const models = ref([]); let scene; let camera; let renderer; let controls; let observer; let animationId; let centerlineGroup; let disposed = false; const controllers = new Map()
function normalized() { const input = props.models.length ? props.models : (props.src ? [{ id: 'legacy', name: '模型', src: props.src, color: '#e2745e', opacity: props.opacity, visible: true }] : []); return input.map((m, i) => ({ id: m.id || `model-${i}`, name: m.name || `模型 ${i + 1}`, src: m.src || m.url, color: m.color || '#e2745e', opacity: Number(m.opacity ?? props.opacity), visible: m.visible !== false })) }
function syncModels() {
  for (const model of models.value) {
    const mesh = scene?.getObjectByName(`mesh-${model.id}`)
    if (!mesh) {
      if (model.visible) loadOne(model)
      continue
    }
    mesh.visible = model.visible
    mesh.material.color.set(model.color)
    mesh.material.opacity = model.opacity
    mesh.material.transparent = model.opacity < 1
    mesh.material.depthWrite = model.opacity >= 1
    mesh.material.needsUpdate = true
  }
  fitScene()
  emit('update:models', models.value)
}
function disposeObject(o) { o?.traverse((c) => { c.geometry?.dispose(); (Array.isArray(c.material) ? c.material : [c.material]).filter(Boolean).forEach((m) => m.dispose()) }) }
function resize() { if (!renderer || !container.value) return; const w = Math.max(container.value.clientWidth, 1); const h = Math.max(container.value.clientHeight, 1); camera.aspect = w / h; camera.updateProjectionMatrix(); renderer.setSize(w, h) }
function animate() { if (disposed) return; animationId = requestAnimationFrame(animate); controls.update(); renderer.render(scene, camera) }
function clearModel(id) { const old = scene.getObjectByName(`mesh-${id}`); if (old) { scene.remove(old); disposeObject(old) } }
async function loadOne(model) { if (!model.src || !model.visible) return; controllers.get(model.id)?.abort(); const controller = new AbortController(); controllers.set(model.id, controller); try { const response = await fetch(model.src, { signal: controller.signal, cache: 'no-store' }); if (!response.ok) throw new Error(`模型下载失败：HTTP ${response.status}`); const geometry = new STLLoader().parse(await response.arrayBuffer()); geometry.computeBoundingBox(); if (geometry.boundingBox.isEmpty()) throw new Error('模型包围盒无效'); clearModel(model.id); const material = new THREE.MeshPhongMaterial({ color: model.color, transparent: model.opacity < 1, opacity: model.opacity, depthWrite: model.opacity >= 1, wireframe: props.wireframe }); const mesh = new THREE.Mesh(geometry, material); mesh.name = `mesh-${model.id}`; scene.add(mesh); fitScene(); drawCenterline() } catch (error) { if (error.name !== 'AbortError') { status.value = error.message; emit('error', error.message) } } }
function fitScene() { const box = new THREE.Box3(); scene.traverse((o) => { if (o.isMesh) box.expandByObject(o) }); if (box.isEmpty()) return; const center = box.getCenter(new THREE.Vector3()); const size = box.getSize(new THREE.Vector3()); const extent = Math.max(size.x, size.y, size.z, 1); const distance = extent / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2))) * 1.8; if (centerlineGroup) centerlineGroup.position.copy(center).negate(); camera.position.set(0, 0, distance); camera.near = Math.max(distance / 1000, .001); camera.far = distance * 100; camera.updateProjectionMatrix(); controls.target.set(0, 0, 0); controls.update() }
function drawCenterline() { if (centerlineGroup) { scene.remove(centerlineGroup); disposeObject(centerlineGroup); centerlineGroup = null } const result = props.centerline; if (!result?.points_ras_mm?.length) return; const points = result.points_ras_mm; const vertices = []; for (const [a, b] of result.edges || []) if (points[a] && points[b]) vertices.push(...points[a], ...points[b]); centerlineGroup = new THREE.Group(); const geometry = new THREE.BufferGeometry(); geometry.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3)); centerlineGroup.add(new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({ color: 0xff0000 }))); const box = new THREE.Box3(); scene.traverse((o) => { if (o.isMesh) box.expandByObject(o) }); centerlineGroup.position.copy(box.isEmpty() ? new THREE.Vector3() : box.getCenter(new THREE.Vector3()).negate()); scene.add(centerlineGroup); fitScene() }
async function reload() { models.value = normalized(); for (const model of models.value) { if (!model.visible) clearModel(model.id); else await loadOne(model) }; for (const child of [...scene.children]) if (child.isMesh && !models.value.some((m) => `mesh-${m.id}` === child.name && m.visible)) { scene.remove(child); disposeObject(child) }; drawCenterline(); status.value = '' }
onMounted(() => { scene = new THREE.Scene(); scene.background = new THREE.Color(0x18212c); camera = new THREE.PerspectiveCamera(45, 1, .001, 10000); renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true }); renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2)); container.value.appendChild(renderer.domElement); scene.add(new THREE.AmbientLight(0xffffff, .8)); const light = new THREE.DirectionalLight(0xffffff, 1.8); light.position.set(100, 200, 100); scene.add(light); controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true; observer = new ResizeObserver(resize); observer.observe(container.value); window.addEventListener('resize', resize); resize(); animate(); reload() })
watch(() => props.models, reload, { deep: true }); watch(() => [props.src, props.centerline, props.opacity, props.wireframe], reload, { deep: true })
onBeforeUnmount(() => { disposed = true; controllers.forEach((c) => c.abort()); cancelAnimationFrame(animationId); observer?.disconnect(); window.removeEventListener('resize', resize); controls?.dispose(); disposeObject(scene); renderer?.dispose(); renderer?.forceContextLoss(); renderer?.domElement.remove() }); defineExpose({ getScreenshot() { if (!renderer) return null; renderer.render(scene, camera); return renderer.domElement.toDataURL('image/png') } })
</script>
<style scoped>
.viewer-wrapper { position: relative; min-height: 350px; background: #18212c; overflow: hidden; }.mesh-viewer { width: 100%; height: 430px; min-height: 350px; }.model-tree { position: absolute; z-index: 2; top: 8px; left: 8px; width: 250px; padding: 10px; color: #eef6ff; background: #172535dd; border-radius: 6px; font-size: 12px; }.model-row { display: grid; grid-template-columns: 18px 1fr 24px 70px; gap: 5px; align-items: center; margin-top: 8px; }.model-row input[type='range'] { width: 70px; }.viewer-status { position: absolute; inset: 0; display: grid; place-items: center; color: #e2e8f0; pointer-events: none; }
</style>