<template>
  <div class="slice-preview">
    <img v-if="imageUrl" :src="imageUrl" :alt="title" :class="{ mirrored: flipped }" @error="failed = true" />
    <div v-if="!imageUrl || failed" class="preview-state" role="status">{{ failed ? '切片加载失败，请刷新病例' : src ? '正在加载切片…' : '导入影像后查看' }}</div>
  </div>
</template>

<script setup>
import { ref, watch } from 'vue'
import { api } from '../api/client'
const props = defineProps({ src: String, title: String, flipped: Boolean })
const emit = defineEmits(['stale'])
const imageUrl = ref(''), failed = ref(false)
watch(() => props.src, async (src, _, cleanup) => {
  const controller = new AbortController()
  let url
  cleanup(() => { controller.abort(); if (url) URL.revokeObjectURL(url) })
  imageUrl.value = ''; failed.value = false
  if (!src) return
  try {
    const response = await api.get(src.replace(/^\/api\//, '/'), { responseType: 'blob', signal: controller.signal })
    if (controller.signal.aborted) return
    url = URL.createObjectURL(response.data)
    imageUrl.value = url
  } catch (error) {
    if (controller.signal.aborted) return
    failed.value = true
    if (error.response?.status === 409) emit('stale')
  }
}, { immediate: true })
</script>

<style scoped>
.slice-preview { position: absolute; inset: 0; }
img { display: block; width: 100%; height: 100%; object-fit: contain; }
.mirrored { transform: scaleX(-1); }
.preview-state { position: absolute; inset: 0; display: grid; place-content: center; color: #9cb0c1; font-size: 13px; }
</style>
