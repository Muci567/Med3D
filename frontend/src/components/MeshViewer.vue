<template>
  <div class="viewer-wrapper">
    <div ref="container" class="mesh-viewer"></div>

    <div v-if="status" class="viewer-status">
      {{ status }}
    </div>
  </div>
</template>

<script setup>
import {
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from 'vue'
import * as THREE from 'three'
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'

const props = defineProps({
  src: {
    type: String,
    default: '',
  },
  centerline: { type: Object, default: null },
  opacity: {
    type: Number,
    default: 1,
  },
  wireframe: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['error'])

const container = ref(null)
const status = ref('正在加载模型…')

let scene
let camera
let renderer
let controls
let mesh
let centerlineGroup
let observer
let animationId
let controller

let disposed = false
let loadId = 0

function disposeObject(object) {
  const geometries = new Set()
  const materials = new Set()
  const textures = new Set()

  object.traverse((child) => {
    if (child.geometry) {
      geometries.add(child.geometry)
    }

    const list = (
      Array.isArray(child.material)
        ? child.material
        : child.material
          ? [child.material]
          : []
    )

    list.forEach((material) => {
      materials.add(material)

      Object.values(material).forEach((value) => {
        if (value?.isTexture) {
          textures.add(value)
        }
      })
    })
  })

  textures.forEach((texture) => texture.dispose())
  materials.forEach((material) => material.dispose())
  geometries.forEach((geometry) => geometry.dispose())
}

function resize() {
  if (
    disposed
      || !container.value
      || !renderer
  ) {
    return
  }

  const width = Math.max(
    container.value.clientWidth,
    1,
  )
  const height = Math.max(
    container.value.clientHeight,
    1,
  )

  camera.aspect = width / height
  camera.updateProjectionMatrix()
  renderer.setSize(width, height)
}

function animate() {
  if (disposed) return

  animationId = requestAnimationFrame(animate)

  controls.update()
  renderer.render(scene, camera)
}

async function loadMesh() {
  controller?.abort()
  const id = ++loadId
  if (!props.src) {
    if (mesh) {
      scene.remove(mesh)
      disposeObject(mesh)
      mesh = null
    }
    status.value = ''
    drawCenterline()
    return
  }
  controller = new AbortController()

  status.value = '正在加载模型…'

  let geometry
  let candidate

  try {
    const response = await fetch(
      props.src,
      {
        signal: controller.signal,
        cache: 'no-store',
      },
    )

    if (!response.ok) {
      const data = await response.json().catch(
        () => ({}),
      )

      throw new Error(
        data.message
          || `模型下载失败：HTTP ${response.status}`,
      )
    }

    const buffer = await response.arrayBuffer()

    // 防止组件卸载或下一次加载后，旧请求继续创建 GPU 对象。
    if (disposed || id !== loadId) return

    geometry = new STLLoader().parse(buffer)
    geometry.computeBoundingBox()

    const box = geometry.boundingBox

    if (
      box.isEmpty()
        || !Number.isFinite(
          box.min.x
            + box.min.y
            + box.min.z
            + box.max.x
            + box.max.y
            + box.max.z,
        )
    ) {
      throw new Error('模型包围盒无效')
    }

    const center = box.getCenter(
      new THREE.Vector3(),
    )
    const size = box.getSize(
      new THREE.Vector3(),
    )

    const maxDim = Math.max(
      size.x,
      size.y,
      size.z,
    )

    if (!(maxDim > 0)) {
      throw new Error('模型尺寸无效')
    }

    const material = new THREE.MeshPhongMaterial({
      color: 0xe2745e,
      specular: 0x333333,
      shininess: 70,
      transparent: props.opacity < 1,
      opacity: props.opacity,
      wireframe: props.wireframe,
      depthWrite: props.opacity >= 1,
    })

    candidate = new THREE.Mesh(
      geometry,
      material,
    )

    // 仅移动展示对象，不改写 STL 顶点坐标。
    candidate.position.copy(center).negate()

    const fit = Math.max(
      1,
      1 / camera.aspect,
    )

    const distance = (
      maxDim
        / (
          2 * Math.tan(
            THREE.MathUtils.degToRad(
              camera.fov / 2,
            ),
          )
        )
        * 1.6
        * fit
    )

    camera.near = Math.max(
      distance / 1000,
      0.001,
    )
    camera.far = distance * 100

    camera.position.set(
      0,
      0,
      distance,
    )
    camera.updateProjectionMatrix()

    controls.target.set(0, 0, 0)
    controls.update()

    // 新模型完整加载成功后再替换旧模型。
    if (mesh) {
      scene.remove(mesh)
      disposeObject(mesh)
    }

    mesh = candidate
    scene.add(mesh)

    geometry = null
    candidate = null

    status.value = ''
    drawCenterline()
  } catch (error) {
    if (
      error.name !== 'AbortError'
        && !disposed
        && id === loadId
    ) {
      status.value = (
        error.message || '模型加载失败'
      )

      emit('error', status.value)
    }
  } finally {
    if (candidate) {
      disposeObject(candidate)
    } else {
      geometry?.dispose()
    }
  }
}

function drawCenterline() {
  if (!scene || disposed) return
  if (centerlineGroup) {
    scene.remove(centerlineGroup)
    disposeObject(centerlineGroup)
    centerlineGroup = null
  }
  const result = props.centerline
  if (!result) return
  try {
    if (result.coordinate_system !== 'RAS' || result.unit !== 'mm') {
      throw new Error('中心线必须使用 RAS/mm 坐标')
    }
    const points = result.points_ras_mm
    if (!points?.length || !points.every((p) => p.length === 3 && p.every(Number.isFinite))) {
      throw new Error('中心线点集为空或包含无效坐标')
    }
    const vertices = []
    for (const [a, b] of result.edges || []) {
      if (!Number.isInteger(a) || !Number.isInteger(b) || !points[a] || !points[b]) {
        throw new Error('中心线边索引无效')
      }
      vertices.push(...points[a], ...points[b])
    }
    const group = new THREE.Group()
    const lineGeometry = new THREE.BufferGeometry()
    lineGeometry.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3))
    group.add(new THREE.LineSegments(lineGeometry, new THREE.LineBasicMaterial({ color: 0x38e8f5 })))
    const pointGeometry = new THREE.BufferGeometry()
    pointGeometry.setAttribute('position', new THREE.Float32BufferAttribute(points.flat(), 3))
    group.add(new THREE.Points(pointGeometry, new THREE.PointsMaterial({ color: 0xffda72, size: 3, sizeAttenuation: false })))
    // 模型和中心线必须共用同一展示平移；不可各自居中后叠加。
    if (mesh) {
      group.position.copy(mesh.position)
    } else {
      pointGeometry.computeBoundingBox()
      const box = pointGeometry.boundingBox
      group.position.copy(box.getCenter(new THREE.Vector3())).negate()
      const size = box.getSize(new THREE.Vector3())
      const extent = Math.max(size.x, size.y, size.z, 1)
      const distance = extent / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2))) * 1.6 * Math.max(1, 1 / camera.aspect)
      camera.near = Math.max(distance / 1000, 0.001)
      camera.far = distance * 100
      camera.position.set(0, 0, distance)
      camera.updateProjectionMatrix()
      controls.target.set(0, 0, 0)
      controls.update()
    }
    centerlineGroup = group
    scene.add(group)
    status.value = ''
  } catch (error) {
    status.value = error.message
    emit('error', error.message)
  }
}

onMounted(() => {
  try {
    scene = new THREE.Scene()
    scene.background = new THREE.Color(
      0x18212c,
    )

    camera = new THREE.PerspectiveCamera(
      45,
      1,
      0.1,
      10000,
    )

    // 保留截图功能，避免导出黑屏。
    renderer = new THREE.WebGLRenderer({
      antialias: true,
      preserveDrawingBuffer: true,
    })

    renderer.setPixelRatio(
      Math.min(
        window.devicePixelRatio || 1,
        2,
      ),
    )

    container.value.appendChild(
      renderer.domElement,
    )

    scene.add(
      new THREE.AmbientLight(
        0xffffff,
        0.7,
      ),
    )

    const key = new THREE.DirectionalLight(
      0xffffff,
      1.8,
    )
    key.position.set(
      100,
      200,
      100,
    )

    const fill = new THREE.DirectionalLight(
      0x88aaff,
      0.8,
    )
    fill.position.set(
      -100,
      -100,
      -100,
    )

    scene.add(key, fill)

    controls = new OrbitControls(
      camera,
      renderer.domElement,
    )
    controls.enableDamping = true

    observer = new ResizeObserver(resize)
    observer.observe(container.value)

    window.addEventListener(
      'resize',
      resize,
    )

    resize()
    animate()
    loadMesh()
  } catch (error) {
    status.value = (
      'WebGL 初始化失败：'
        + error.message
    )

    emit('error', status.value)
  }
})

watch(
  () => props.centerline,
  () => drawCenterline(),
)

watch(
  () => props.src,
  () => {
    if (
      renderer
        && controls
        && !disposed
    ) {
      loadMesh()
    }
  },
)

watch(
  () => [
    props.opacity,
    props.wireframe,
  ],
  () => {
    if (!mesh) return

    mesh.material.opacity = props.opacity
    mesh.material.transparent = props.opacity < 1
    mesh.material.depthWrite = props.opacity >= 1
    mesh.material.wireframe = props.wireframe
    mesh.material.needsUpdate = true
  },
)

// 同步注册生命周期。
// 不能在异步回调中注册卸载清理。
onBeforeUnmount(() => {
  disposed = true
  ++loadId

  // 中止尚未完成的网络加载。
  controller?.abort()

  cancelAnimationFrame(animationId)

  observer?.disconnect()
  window.removeEventListener(
    'resize',
    resize,
  )

  controls?.dispose()

  // 深度释放几何体、材质与纹理。
  if (scene) {
    disposeObject(scene)
    scene.clear()
  }

  if (renderer) {
    renderer.renderLists.dispose()
    renderer.dispose()

    // 强制释放 WebGL 上下文。
    renderer.forceContextLoss()

    renderer.domElement.remove()
  }

  mesh = null
  controls = null
  camera = null
  scene = null
  renderer = null
  observer = null
  controller = null
})

defineExpose({
  getScreenshot() {
    if (
      disposed
        || !renderer
        || (!mesh && !centerlineGroup)
        || status.value
    ) {
      return null
    }

    renderer.render(scene, camera)

    return renderer.domElement.toDataURL(
      'image/png',
    )
  },
})
</script>

<style scoped>
.viewer-wrapper {
  position: relative;
  margin-top: 15px;
}

.mesh-viewer {
  width: 100%;
  height: 430px;
  min-height: 350px;
  border-radius: 8px;
  overflow: hidden;
  background: #18212c;
}

.viewer-status {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  padding: 20px;
  color: #e2e8f0;
  pointer-events: none;
}
</style>
