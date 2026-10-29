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
  opacity: { type: Number, default: 1 },
  wireframe: { type: Boolean, default: false },
})
const container = ref(null)
const message = ref('正在加载模型…')
let scene, camera, renderer, controls, mesh, observer, animation, loadVersion = 0

function disposeMesh() {
  if (!mesh) return
  scene.remove(mesh)
  mesh.geometry.dispose()
  mesh.material.dispose()
  mesh = null
}

function load() {
  const version = ++loadVersion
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
    const center = geometry.boundingBox.getCenter(new THREE.Vector3())
    const radius = Math.max(geometry.boundingBox.getSize(new THREE.Vector3()).length() / 2, 1)
    const halfFov = Math.min(camera.fov * Math.PI / 360, Math.atan(Math.tan(camera.fov * Math.PI / 360) * camera.aspect))
    const distance = radius / Math.sin(halfFov) * 1.25
    // Preserve source RAS/mm vertices. Only the camera is repositioned.
    camera.up.set(0, 0, 1)
    camera.position.copy(center).add(new THREE.Vector3(0, -distance, distance * 0.35))
    camera.near = Math.max(radius / 1000, 0.01)
    camera.far = distance * 20
    camera.updateProjectionMatrix()
    controls.target.copy(center)
    controls.update()
    scene.add(mesh)
    message.value = ''
  }
  if (props.surface) {
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(props.surface.positions, 3))
    geometry.setIndex(props.surface.indices)
    geometry.computeVertexNormals()
    display(geometry)
    return
  }
  new STLLoader().load(props.src, display, undefined, () => {
    if (version === loadVersion) message.value = '模型加载失败，请检查任务文件或重新重建。'
  })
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
      const width = Math.max(container.value.clientWidth, 1)
      const height = Math.max(container.value.clientHeight, 1)
      camera.aspect = width / height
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
watch([() => props.opacity, () => props.wireframe], () => {
  if (!mesh) return
  mesh.material.opacity = props.opacity
  mesh.material.wireframe = props.wireframe
  mesh.material.depthWrite = props.opacity === 1
  mesh.material.needsUpdate = true
})
defineExpose({
  getScreenshot() {
    if (!renderer || !mesh || message.value || props.surface) throw new Error('模型尚未加载完成，或仅为观察预览。')
    renderer.render(scene, camera)
    return renderer.domElement.toDataURL('image/png')
  },
})
onBeforeUnmount(() => {
  ++loadVersion
  cancelAnimationFrame(animation)
  observer?.disconnect()
  controls?.dispose()
  disposeMesh()
  renderer?.dispose()
})
</script>

<style scoped>
.mesh-viewer { position: relative; width: 100%; height: 390px; background: #1a222c; border-radius: 8px; overflow: hidden; }
.mesh-canvas { width: 100%; height: 100%; }
.mesh-message { position: absolute; inset: 0; display: grid; place-content: center; color: #e2e8f0; padding: 24px; text-align: center; }
</style>
