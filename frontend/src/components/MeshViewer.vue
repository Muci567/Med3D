<template>
  <div class="mesh-viewer">
    <div ref="container" class="mesh-canvas"></div>
    <div v-if="message" class="mesh-message" role="status">{{ message }}</div>
  </div>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount, watch } from 'vue'
import * as THREE from 'three'
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'

const props = defineProps({
  src: { type: String, default: '' },
  surface: { type: Object, default: null },
  centerline: { type: Object, default: null },
  opacity: { type: Number, default: 1 },
  wireframe: { type: Boolean, default: false },
})
const container = ref(null)
const message = ref('正在加载模型…')
let scene, camera, renderer, controls, mesh, observer, animation, controller, centerlineGroup, loadVersion = 0
let disposed = false

function disposeCenterline() {
  if (!centerlineGroup) return
  scene.remove(centerlineGroup)
  centerlineGroup.traverse(child => { child.geometry?.dispose(); child.material?.dispose() })
  centerlineGroup = null
}

function fitBox(box) {
  const center = box.getCenter(new THREE.Vector3())
  const radius = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 1)
  const halfFov = Math.min(camera.fov * Math.PI / 360, Math.atan(Math.tan(camera.fov * Math.PI / 360) * camera.aspect))
  const distance = radius / Math.sin(halfFov) * 1.25
  camera.up.set(0, 0, 1)
  camera.position.copy(center).add(new THREE.Vector3(0, -distance, distance * 0.35))
  camera.near = Math.max(radius / 1000, 0.01)
  camera.far = distance * 20
  camera.updateProjectionMatrix()
  controls.target.copy(center)
  controls.update()
}

function resetView() {
  if (!camera || !controls) return
  const box = new THREE.Box3()
  if (mesh) box.expandByObject(mesh)
  if (centerlineGroup) box.expandByObject(centerlineGroup)
  if (!box.isEmpty()) fitBox(box)
}

function drawCenterline() {
  if (!scene || disposed) return
  disposeCenterline()
  const result = props.centerline
  if (!result) return
  try {
    if (result.coordinate_system !== 'RAS' || result.unit !== 'mm') throw Error('中心线坐标必须为 RAS/mm')
    const points = result.points_ras_mm
    if (!points?.length || !points.every(p => p.length === 3 && p.every(Number.isFinite))) throw Error('中心线坐标无效')
    const vertices = []
    for (const [a, b] of result.edges || []) {
      if (!Number.isInteger(a) || !Number.isInteger(b) || !points[a] || !points[b]) throw Error('中心线边索引无效')
      vertices.push(...points[a], ...points[b])
    }
    const group = new THREE.Group()
    const edges = new THREE.BufferGeometry()
    edges.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3))
    group.add(new THREE.LineSegments(edges, new THREE.LineBasicMaterial({ color: 0x38e8f5, depthTest: false, transparent: true })))
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(points.flat(), 3))
    group.add(new THREE.Points(geometry, new THREE.PointsMaterial({ color: 0xffda72, size: 3, sizeAttenuation: false, depthTest: false })))
    // Both geometry types remain in the same source RAS coordinates.
    centerlineGroup = group
    scene.add(group)
    if (!mesh) { geometry.computeBoundingBox(); fitBox(geometry.boundingBox); message.value = '' }
  } catch (error) { message.value = error.message }
}

function disposeMesh() {
  if (!mesh) return
  scene.remove(mesh)
  mesh.geometry.dispose()
  mesh.material.dispose()
  mesh = null
}

async function load() {
  const version = ++loadVersion
  controller?.abort()
  disposeMesh()
  message.value = '正在加载模型…'
  const display = (geometry) => {
    if (version !== loadVersion) {
      geometry.dispose()
      return
    }
    mesh = new THREE.Mesh(geometry, new THREE.MeshPhongMaterial({
      color: props.surface ? 0xe5b76a : 0xe2745e, shininess: 60, transparent: true,
      side: props.surface ? THREE.DoubleSide : THREE.FrontSide,
      opacity: props.opacity, wireframe: props.wireframe, depthWrite: props.opacity === 1,
    }))
    geometry.computeBoundingBox()
    fitBox(geometry.boundingBox)
    scene.add(mesh)
    message.value = ''
    drawCenterline()
  }
  if (props.surface) {
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(props.surface.positions, 3))
    geometry.setIndex(props.surface.indices)
    geometry.computeVertexNormals()
    display(geometry)
    return
  }
  if (!props.src) { message.value = ''; drawCenterline(); return }
  controller = new AbortController()
  try {
    const response = await fetch(props.src, { signal: controller.signal, cache: 'no-store' })
    if (!response.ok) throw Error(`模型下载失败：HTTP ${response.status}`)
    const buffer = await response.arrayBuffer()
    if (disposed || version !== loadVersion) return
    const geometry = new STLLoader().parse(buffer)
    geometry.computeBoundingBox()
    if (geometry.boundingBox.isEmpty() || !geometry.attributes.position.array.every(Number.isFinite)) {
      geometry.dispose(); throw Error('模型坐标无效')
    }
    display(geometry)
  } catch (error) {
    if (!disposed && version === loadVersion && error.name !== 'AbortError') message.value = error.message
  }
}

onMounted(() => {
  try {
    scene = new THREE.Scene()
    scene.background = new THREE.Color(0x1a222c)
    camera = new THREE.PerspectiveCamera(45, 1, 0.1, 10000)
    renderer = new THREE.WebGLRenderer({ antialias: true })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    container.value.appendChild(renderer.domElement)
    controls = new OrbitControls(camera, renderer.domElement)
    controls.enableDamping = true
    scene.add(new THREE.HemisphereLight(0xffffff, 0x334455, 2))
    const light = new THREE.DirectionalLight(0xffffff, 2)
    light.position.set(1, -1, 2)
    scene.add(light)
    const resize = () => {
      const width = container.value.clientWidth
      const height = container.value.clientHeight
      if (!width || !height) return
      // Retain the view direction and fit when a side panel narrows the viewport.
      const halfFov = aspect => Math.min(camera.fov * Math.PI / 360, Math.atan(Math.tan(camera.fov * Math.PI / 360) * aspect))
      const previousFov = halfFov(camera.aspect)
      camera.aspect = width / height
      if (mesh || centerlineGroup) {
        camera.position.sub(controls.target).multiplyScalar(Math.sin(previousFov) / Math.sin(halfFov(camera.aspect))).add(controls.target)
      }
      camera.updateProjectionMatrix()
      renderer.setSize(width, height)
    }
    resize()
    observer = new ResizeObserver(resize)
    observer.observe(container.value)
    const animate = () => {
      animation = requestAnimationFrame(animate)
      controls.update()
      renderer.render(scene, camera)
    }
    animate()
    load()
  } catch (error) { message.value = `无法启动三维查看器：${error.message}` }
})

watch([() => props.src, () => props.surface], () => { if (renderer && controls) load() })
watch(() => props.centerline, drawCenterline)
watch([() => props.opacity, () => props.wireframe], () => {
  if (!mesh) return
  mesh.material.opacity = props.opacity
  mesh.material.wireframe = props.wireframe
  mesh.material.depthWrite = props.opacity === 1
  mesh.material.needsUpdate = true
})
defineExpose({
  resetView,
  getScreenshot() {
    if (!renderer || !mesh || message.value || props.surface) throw new Error('模型尚未加载完成，或仅为观察预览。')
    renderer.render(scene, camera)
    return renderer.domElement.toDataURL('image/png')
  },
})
onBeforeUnmount(() => {
  disposed = true
  ++loadVersion
  controller?.abort()
  cancelAnimationFrame(animation)
  observer?.disconnect()
  controls?.dispose()
  disposeMesh()
  disposeCenterline()
  scene?.clear()
  renderer?.renderLists.dispose()
  renderer?.dispose()
  renderer?.forceContextLoss()
  renderer?.domElement.remove()
})
</script>

<style scoped>
.mesh-viewer { position: relative; width: 100%; height: 390px; background: #1a222c; border-radius: 8px; overflow: hidden; }
.mesh-canvas { width: 100%; height: 100%; }
.mesh-message { position: absolute; inset: 0; display: grid; place-content: center; color: #e2e8f0; padding: 24px; text-align: center; }
</style>
