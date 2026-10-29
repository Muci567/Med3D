<template>
  <div ref="container" class="mesh-viewer"></div>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount, watch } from 'vue'
import * as THREE from 'three'
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'

const props = defineProps({
  opacity: { type: Number, default: 1.0 },
  wireframe: { type: Boolean, default: false }
})

const container = ref(null)
let scene, camera, renderer, controls
let mainMaterial = null

onMounted(() => {
  scene = new THREE.Scene()
  scene.background = new THREE.Color(0x1e1e1e)

  camera = new THREE.PerspectiveCamera(45, container.value.clientWidth / container.value.clientHeight, 0.1, 1000)
  
  renderer = new THREE.WebGLRenderer({ antialias: true })
  renderer.setSize(container.value.clientWidth, container.value.clientHeight)
  renderer.setPixelRatio(window.devicePixelRatio) 
  container.value.appendChild(renderer.domElement)

  scene.add(new THREE.AmbientLight(0xffffff, 0.6))
  const dirLight1 = new THREE.DirectionalLight(0xffffff, 1.5)
  dirLight1.position.set(100, 200, 100)
  scene.add(dirLight1)
  const dirLight2 = new THREE.DirectionalLight(0x88aaff, 0.8)
  dirLight2.position.set(-100, -100, -100)
  scene.add(dirLight2)

  const loader = new STLLoader()
  loader.load('http://127.0.0.1:8000/api/download_stl/model_mid.stl?t=' + Date.now(), (geometry) => {
    mainMaterial = new THREE.MeshPhongMaterial({ 
      color: 0xe74c3c, 
      specular: 0x333333, 
      shininess: 80,
      transparent: true, 
      opacity: props.opacity,
      wireframe: props.wireframe,
      depthWrite: true 
    })
    const mesh = new THREE.Mesh(geometry, mainMaterial)
    
    geometry.computeBoundingBox()
    const box = geometry.boundingBox
    const center = new THREE.Vector3()
    box.getCenter(center)
    mesh.position.sub(center) 
    
    const size = new THREE.Vector3()
    box.getSize(size)
    const maxDim = Math.max(size.x, size.y, size.z)
    const fov = camera.fov * (Math.PI / 180)
    let cameraZ = Math.abs(maxDim / 2 / Math.tan(fov / 2))
    cameraZ *= 1.6 
    camera.position.set(0, 0, cameraZ)
    
    scene.add(mesh)
  })

  controls = new OrbitControls(camera, renderer.domElement)
  controls.enableDamping = true
  controls.dampingFactor = 0.05

  const handleResize = () => {
    if (!container.value) return
    camera.aspect = container.value.clientWidth / container.value.clientHeight
    camera.updateProjectionMatrix()
    renderer.setSize(container.value.clientWidth, container.value.clientHeight)
  }
  window.addEventListener('resize', handleResize)

  const animate = () => {
    requestAnimationFrame(animate)
    controls.update()
    renderer.render(scene, camera)
  }
  animate()

  onBeforeUnmount(() => {
    window.removeEventListener('resize', handleResize)
    renderer.dispose()
  })
})

watch(() => props.opacity, (newVal) => {
  if (mainMaterial) {
    mainMaterial.opacity = newVal
    mainMaterial.needsUpdate = true
  }
})

watch(() => props.wireframe, (newVal) => {
  if (mainMaterial) {
    mainMaterial.wireframe = newVal
    mainMaterial.needsUpdate = true
  }
})

// 【新增】暴露截图方法给父组件
defineExpose({
  getScreenshot: () => {
    if (!renderer) return null
    renderer.render(scene, camera) 
    return renderer.domElement.toDataURL("image/png")
  }
})
</script>

<style scoped>
.mesh-viewer {
  width: 100%; 
  height: 100%; 
  min-height: 350px; 
  border-radius: 8px; 
  overflow: hidden; 
  box-shadow: inset 0 0 20px rgba(0,0,0,0.8);
}
</style>