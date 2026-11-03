<template>
  <div ref="container" class="img-container slice-editor" :class="{ drawing: editable }"
       @pointerdown="begin" @pointermove="move" @pointerup="finish" @pointercancel="cancel">
    <img ref="image" :src="src" alt="源影像切片，红色为目标分割" draggable="false" @load="loaded" @error="$emit('error')" />
    <svg v-if="rect && (pending.length || points.length)" :style="overlayStyle" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      <g v-for="(stroke, index) in pending" :key="index" :stroke="stroke.operation.op === 'erase' || stroke.operation.mode === 'erase' ? '#63d5ff' : '#ffcd5c'">
        <polygon v-if="stroke.operation.op === 'polygon'" :points="polyline(stroke.pointsUV)" fill="none" stroke-width="0.6" stroke-dasharray="1 0.5" />
        <template v-else><polyline :points="polyline(stroke.pointsUV)" fill="none" stroke-width="0.6" />
        <ellipse v-for="(point, i) in stroke.pointsUV" :key="i" :cx="point[0] * 100" :cy="point[1] * 100" :rx="brushX(stroke.operation.radius_mm)" :ry="brushY(stroke.operation.radius_mm)" fill="none" stroke-width="0.25" /></template>
      </g>
      <polyline v-if="points.length" :points="polyline(points.map(point => point.uv))" fill="none" stroke="#fff" stroke-width="0.6" />
    </svg>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
const props = defineProps({
  src: String, geometry: Object, z: Number, labelId: Number,
  tool: { type: String, default: 'inspect' }, radius: { type: Number, default: 3 },
  disabled: Boolean, pending: { type: Array, default: () => [] },
})
const emit = defineEmits(['stroke', 'load', 'error', 'invalid-stroke'])
const image = ref(null), container = ref(null), rect = ref(null), points = ref([])
const editable = computed(() => !props.disabled && props.tool !== 'inspect')
const overlayStyle = computed(() => ({ left: `${rect.value.left}px`, top: `${rect.value.top}px`, width: `${rect.value.width}px`, height: `${rect.value.height}px` }))
const polygonTool = computed(() => props.tool.startsWith('polygon-'))
let pointer = null, observer, overflow = false
const polyline = (uv) => uv.map(point => `${point[0] * 100},${point[1] * 100}`).join(' ')
const brushX = radius => (radius || props.geometry.spacing[0] / 2) / (props.geometry.shape[0] * props.geometry.spacing[0]) * 100
const brushY = radius => (radius || props.geometry.spacing[1] / 2) / (props.geometry.shape[1] * props.geometry.spacing[1]) * 100
function resize() {
  if (!image.value?.naturalWidth) return
  const width = image.value.clientWidth, height = image.value.clientHeight
  const scale = Math.min(width / image.value.naturalWidth, height / image.value.naturalHeight)
  const fittedWidth = image.value.naturalWidth * scale, fittedHeight = image.value.naturalHeight * scale
  rect.value = { left: (width - fittedWidth) / 2, top: (height - fittedHeight) / 2, width: fittedWidth, height: fittedHeight }
}
function loaded() { resize(); emit('load') }
function sample(event) {
  if (!rect.value) return null
  const box = image.value.getBoundingClientRect(), fit = rect.value
  const u = (event.clientX - box.left - fit.left) / fit.width
  const v = (event.clientY - box.top - fit.top) / fit.height
  if (u < 0 || u >= 1 || v < 0 || v >= 1) return null
  const [nx, ny] = props.geometry.shape
  const index = [Math.floor(u * nx), ny - 1 - Math.floor(v * ny), props.z]
  const world = props.geometry.affine.slice(0, 3).map(row => row[0] * index[0] + row[1] * index[1] + row[2] * index[2] + row[3])
  return { world, uv: [(index[0] + .5) / nx, 1 - (index[1] + .5) / ny] }
}
function begin(event) {
  if (!editable.value || event.button !== 0 || pointer !== null) return
  const point = sample(event)
  if (!point) return
  event.preventDefault()
  pointer = event.pointerId
  container.value.setPointerCapture(pointer)
  points.value = [point]
  overflow = false
}
function move(event) {
  if (event.pointerId !== pointer || props.tool === 'fill') return
  const point = sample(event), previous = points.value.at(-1)
  if (point && point.world.some((value, index) => value !== previous.world[index])) {
    if (points.value.length >= (polygonTool.value ? 512 : 2000)) { overflow = true; return }
    points.value.push(point)
  }
}
function finish(event) {
  if (event.pointerId !== pointer || !editable.value) return cancel()
  move(event)
  if (overflow) { emit('invalid-stroke', '轮廓点过多，请分成更小区域绘制。此笔未加入草稿。'); return cancel() }
  const operation = { op: props.tool, label_id: props.labelId, slice_axis: 2, overwrite: false }
  if (polygonTool.value) {
    if (points.value.length > 1 && points.value[0].world.every((value, index) => value === points.value.at(-1).world[index])) points.value.pop()
    if (points.value.length < 3) { emit('invalid-stroke', '圈选至少需要三个不同体素，请按住鼠标沿边界绘制。'); return cancel() }
    Object.assign(operation, { op: 'polygon', mode: props.tool === 'polygon-erase' ? 'erase' : 'add', vertices_ras_mm: points.value.map(point => point.world) })
  }
  else if (props.tool === 'fill') operation.seed_ras_mm = points.value[0].world
  else Object.assign(operation, { points_ras_mm: points.value.map(point => point.world), radius_mm: props.radius })
  emit('stroke', { operation, pointsUV: points.value.map(point => point.uv) })
  cancel()
}
function cancel() { if (pointer !== null && container.value?.hasPointerCapture(pointer)) container.value.releasePointerCapture(pointer); pointer = null; points.value = [] }
watch(() => props.src, () => { cancel(); rect.value = null })
watch(editable, value => { if (!value) cancel() })
watch(() => props.tool, cancel)
onMounted(() => { observer = new ResizeObserver(resize); observer.observe(container.value) })
onBeforeUnmount(() => { cancel(); observer?.disconnect() })
</script>

<style scoped>
.slice-editor { position: relative; }
.slice-editor.drawing { cursor: crosshair; touch-action: none; }
.slice-editor svg { position: absolute; pointer-events: none; }
.slice-editor img { user-select: none; }
</style>
