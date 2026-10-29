<template>
  <div class="app-container" :class="{ 'dark-mode': isDark }">
    <header>
      <div class="logo"><h1>MedRecon 医学影像三维重建</h1><span class="badge">三模块联调版</span></div>
      <el-switch v-model="isDark" active-text="阅片暗黑模式" aria-label="阅片暗黑模式" />
    </header>
    <el-alert v-if="connectionError" :title="connectionError" type="error" show-icon :closable="false" />
    <div class="workspace-grid">
      <aside>
        <el-card shadow="never" class="custom-card">
          <template #header><div class="card-header">影像导入与病例</div></template>
          <label>已有病例</label>
          <el-select :model-value="currentCase?.case_id" placeholder="选择已上传病例" @change="loadCase" :disabled="uploading || submitting">
            <el-option v-for="item in cases" :key="item.case_id" :value="item.case_id" :label="caseLabel(item)" />
          </el-select>
          <div class="form-row">
            <div><label>上传格式</label><el-select v-model="uploadType"><el-option label="NIfTI 文件" value="nifti" /><el-option label="DICOM 文件夹" value="dicom" /></el-select></div>
            <div><label>NIfTI 影像模态</label><el-select v-model="modality"><el-option label="CT（HU）" value="CT" /><el-option label="MR" value="MR" /></el-select></div>
          </div>
          <el-input v-if="uploadType === 'dicom'" v-model="seriesUid" placeholder="多序列时填写 Series UID" aria-label="DICOM Series UID" />
          <label class="upload-control">
            <input :key="uploadType" type="file" :accept="uploadType === 'nifti' ? '.nii,.nii.gz' : undefined" :webkitdirectory="uploadType === 'dicom' ? '' : undefined" :multiple="uploadType === 'dicom'" :disabled="uploading || submitting" @change="uploadCase" />
            <span>{{ uploading ? '正在上传并校验…' : '上传为新病例' }}</span>
          </label>
          <p class="hint">NIfTI 模态由你指定；DICOM 从影像标签读取。每次上传创建独立病例。</p>
          <p v-if="currentCase" class="hint">{{ currentCase.geometry.shape.join(' × ') }} 体素 · {{ currentCase.geometry.spacing.map(v => v.toFixed(2)).join(' × ') }} mm</p>
        </el-card>
        <el-card shadow="never" class="custom-card">
          <template #header><div class="card-header">分割与三维重建</div></template>
          <label>分割方法</label>
          <el-select v-model="method" :disabled="busy">
            <el-option label="肝脏 AI · TotalSegmentator / nnU-Net" value="liver-ai" :disabled="!capabilities.liver_ai_ready || currentCase?.geometry.modality === 'MR'" />
            <el-option label="强度阈值（半自动）" value="threshold" />
            <el-option label="区域增长（RAS 种子）" value="region-grow" />
          </el-select>
          <p v-if="method === 'liver-ai'" class="hint">{{ capabilities.liver_ai_message }}。仅支持 CT；使用真实预训练模型。</p>
          <div v-if="method !== 'liver-ai'" class="form-row">
            <div><label>阈值下限</label><el-input-number v-model="lower" :disabled="busy" controls-position="right" aria-label="阈值下限" /></div>
            <div><label>阈值上限</label><el-input-number v-model="upper" :disabled="busy" controls-position="right" aria-label="阈值上限" /></div>
          </div>
          <div v-if="method === 'region-grow'"><label>种子坐标（RAS mm，JSON 数组）</label><el-input v-model="seedsText" type="textarea" placeholder="[[12, 20, 35]]" :disabled="busy" aria-label="区域增长种子" /></div>
          <div class="form-row"><el-checkbox v-model="fillHoles" :disabled="busy">填充内部孔洞</el-checkbox><el-checkbox v-model="largestOnly" :disabled="busy">仅保留最大连通域</el-checkbox></div>
          <el-button type="success" class="action-btn" @click="startSegmentation" :disabled="!currentCase || busy || uploading" :loading="activeTask?.kind === 'segmentation' && busy">开始分割</el-button>
          <label>Taubin 平滑迭代次数（0 关闭）</label>
          <el-input-number v-model="smoothing" :min="0" :max="100" :disabled="busy" aria-label="平滑迭代次数" />
          <el-button type="primary" class="action-btn" @click="startReconstruction" :disabled="!segmentation || busy || uploading" :loading="activeTask?.kind === 'reconstruction' && busy">生成三维模型</el-button>
          <p class="hint">模型保留源影像 RAS/mm 坐标，生成 high、mid、low 三档 STL 和 Word 报告。</p>
        </el-card>
        <el-card shadow="never" class="custom-card">
          <template #header><div class="card-header">体积与任务状态</div></template>
          <div class="stat-box"><div><span>分割体积</span><strong>{{ segmentation ? segmentation.target.volume_ml.toFixed(2) : '—' }} <small>mL</small></strong></div><div><span>目标体素</span><strong>{{ segmentation?.target.voxel_count?.toLocaleString() ?? '—' }}</strong></div></div>
          <p v-if="activeTask" role="status">{{ activeTask.kind === 'segmentation' ? '分割' : '重建' }}任务：<el-tag :type="activeTask.status === 'FAILED' ? 'danger' : activeTask.status === 'SUCCESS' ? 'success' : 'warning'">{{ activeTask.status }}</el-tag></p>
          <el-alert v-if="activeTask?.error" :title="taskErrorMessage(activeTask)" type="error" :closable="false" />
          <el-button v-if="currentCase" size="small" :disabled="submitting" @click="loadCase(currentCase.case_id)">刷新病例状态</el-button>
          <div class="log-container"><p v-for="(log, index) in logs" :key="index"><time>{{ log.time }}</time> {{ log.message }}</p></div>
        </el-card>
      </aside>
      <main>
        <el-card shadow="never" class="custom-card">
          <template #header><div class="card-header">原图网格切片与分割叠加</div></template>
          <el-empty v-if="!currentCase" description="上传影像或选择已有病例后开始" />
          <template v-else>
            <div class="slice-toolbar"><span>Z 层 {{ currentZ }} / {{ maxZ }}</span><el-checkbox v-model="showOverlay" :disabled="!segmentation">显示分割叠加</el-checkbox></div>
            <el-slider v-model="currentZ" :min="0" :max="maxZ" aria-label="Z 层切片" />
            <div class="form-row window-controls"><div><label>窗位</label><el-input-number v-model="windowCenter" aria-label="窗位" /></div><div><label>窗宽</label><el-input-number v-model="windowWidth" :min="1" aria-label="窗宽" /></div></div>
            <div class="img-container"><img :key="previewUrl" :src="previewUrl" alt="源影像切片，红色为目标分割" @error="previewFailed = true" @load="previewFailed = false" /></div>
            <p v-if="previewFailed" class="error-text">切片加载失败，请刷新病例状态或检查后端服务。</p>
            <p class="hint">显示源网格 Z 层；斜向影像未重采样为标准轴位。红色叠加使用同一网格。</p>
            <div v-if="segmentation" class="download-row"><a :href="segmentation.downloads['mask.nii.gz']" download>下载掩膜</a><a :href="segmentation.downloads['run.json']" download>分割记录</a><a :href="segmentation.downloads['label.json']" download>标签字典</a></div>
          </template>
        </el-card>
        <el-card shadow="never" class="custom-card">
          <template #header><div class="card-header">三维表面模型与导出</div></template>
          <el-alert v-if="qualityFailure" title="表面质量检查未通过，正式模型未生成" description="当前分割表面存在异常连接或其他网格质量问题。下方仅供观察；STL 和报告导出仍被阻止。请检查分割掩膜及重建算法。" type="warning" show-icon :closable="false" />
          <p v-if="surfaceLoading" role="status">正在生成三维观察预览…</p>
          <p v-if="surfaceError" class="error-text">{{ surfaceError }} <el-button size="small" @click="loadSurfacePreview(activeTask, generation)">重试预览</el-button></p>
          <el-empty v-if="!reconstruction && !surface && !surfaceLoading" :description="qualityFailure ? '重建未通过质检，当前没有可显示的观察预览' : busy ? '正在处理，请等待任务完成' : '完成分割后，点击生成三维模型'" />
          <template v-if="reconstruction || surface">
            <div class="render-controls">
              <el-select v-if="reconstruction" v-model="lod" aria-label="模型细节等级"><el-option v-for="(_, level) in manifest.lods" :key="level" :value="level" :label="level.toUpperCase()" /></el-select>
              <el-tag v-else type="warning">仅供观察 · 未通过质检</el-tag>
              <span>透明度</span><el-slider v-model="opacity" :min="0.1" :max="1" :step="0.1" aria-label="模型透明度" /><el-switch v-model="wireframe" active-text="线框" aria-label="线框" />
            </div>
            <MeshViewer :src="meshUrl" :surface="surface" :opacity="opacity" :wireframe="wireframe" />
            <p v-if="surface" class="hint">{{ surface.coordinate_system }} / {{ surface.unit }} · {{ surface.n_faces.toLocaleString() }} 面。保留所有分割结构，未删除碎片或修改原始掩膜。基础检查不包含全局自相交和顶点流形检查。</p>
            <template v-if="reconstruction">
            <div class="quality-panel">
              <el-tag :type="lodQuality?.details.is_watertight ? 'success' : 'danger'">水密性：{{ lodQuality?.details.is_watertight ? '通过' : '未通过' }}</el-tag>
              <el-tag :type="lodQuality?.details.is_winding_consistent ? 'success' : 'danger'">面片绕序：{{ lodQuality?.details.is_winding_consistent ? '一致' : '不一致' }}</el-tag>
              <el-tag type="info">{{ manifest.coordinate_system }} / {{ manifest.unit }} · {{ manifest.lods[lod].n_faces.toLocaleString() }} 面</el-tag>
            </div>
            <p class="hint">质检范围：基础表面检查。未检查：{{ lodQuality?.unchecked?.map(item => ({ self_intersection: '全局自相交', vertex_manifold: '顶点流形' }[item] || item)).join('、') }}。</p>
            <p class="hint">High 网格体积 {{ (manifest.volume_mm3 / 1000).toFixed(2) }} mL；分割体素体积 {{ segmentation.target.volume_ml.toFixed(2) }} mL。表面插值与平滑可能产生差异。</p>
            <div class="download-row"><a :href="meshUrl" download>下载 {{ lod.toUpperCase() }} STL</a><a :href="reconstruction.downloads['model_manifest.json']" download>模型清单</a><a :href="reconstruction.downloads[manifest.report_file]" download>Word 报告</a></div>
            </template>
          </template>
        </el-card>
      </main>
    </div>
  </div>
</template>

<script setup>
import { ref, shallowRef, computed, onMounted, onBeforeUnmount, defineAsyncComponent } from 'vue'
import { ElMessage } from 'element-plus'
const MeshViewer = defineAsyncComponent(() => import('./components/MeshViewer.vue'))
import { api, errorMessage } from './api/client'

const isDark = ref(false), cases = ref([]), currentCase = ref(null)
const capabilities = ref({ liver_ai_ready: false }), connectionError = ref('')
const uploadType = ref('nifti'), modality = ref('CT'), seriesUid = ref(''), uploading = ref(false)
const method = ref('threshold'), lower = ref(300), upper = ref(3000), seedsText = ref('[]')
const fillHoles = ref(false), largestOnly = ref(false), smoothing = ref(10)
const segmentation = ref(null), reconstruction = ref(null), activeTask = ref(null), submitting = ref(false), loadingCase = ref(false)
const surface = shallowRef(null), surfaceLoading = ref(false), surfaceError = ref('')
const currentZ = ref(0), showOverlay = ref(true), windowCenter = ref(40), windowWidth = ref(400), previewFailed = ref(false)
const opacity = ref(1), wireframe = ref(false), lod = ref('mid'), logs = ref([])
let timer, generation = 0, mounted = true
const busy = computed(() => submitting.value || loadingCase.value || ['PENDING', 'RUNNING'].includes(activeTask.value?.status))
const maxZ = computed(() => Math.max((currentCase.value?.geometry.shape[2] || 1) - 1, 0))
const manifest = computed(() => reconstruction.value?.manifest)
const lodQuality = computed(() => manifest.value?.lods[lod.value]?.quality_check)
const meshUrl = computed(() => reconstruction.value?.downloads[manifest.value?.lods[lod.value]?.file])
const isQualityFailure = (task) => task?.kind === 'reconstruction' && task.status === 'FAILED' && (task.error?.code === 'MESH_QUALITY_FAILED' || (task.error?.code === 'INVALID_INPUT' && task.error?.message?.startsWith('Mesh quality check failed:')))
const taskErrorMessage = (task) => isQualityFailure(task) ? '三维表面未通过质量检查：存在异常连接或其他表面缺陷。可查看观察预览，正式导出暂不可用。' : task.error.message
const qualityFailure = computed(() => isQualityFailure(activeTask.value) && activeTask.value.source_task_id === currentCase.value?.segmentation_task_id)
const previewUrl = computed(() => currentCase.value ? `/api/cases/${currentCase.value.case_id}/preview?z=${currentZ.value}&overlay=${showOverlay.value}&window_center=${windowCenter.value ?? 40}&window_width=${windowWidth.value ?? 400}&run=${currentCase.value.segmentation_task_id || ''}` : '')
const addLog = (message) => { logs.value.unshift({ message, time: new Date().toLocaleTimeString() }); logs.value = logs.value.slice(0, 20) }
const caseLabel = (item) => `${item.display_name} · ${item.case_id.slice(0, 8)}`
const fail = (error) => { const message = errorMessage(error); ElMessage.error(message); addLog(message) }

async function refreshCases() { cases.value = (await api.get('/cases')).data.cases }

function clearSurface() { surface.value = null; surfaceError.value = ''; surfaceLoading.value = false }

async function loadSurfacePreview(task, token) {
  if (!isQualityFailure(task) || task.source_task_id !== currentCase.value?.segmentation_task_id) return
  surfaceLoading.value = true
  surfaceError.value = ''
  try {
    const result = (await api.get(`/tasks/${task.task_id}/surface-preview`)).data
    if (!mounted || token !== generation || activeTask.value?.task_id !== task.task_id) return
    if (result.preview_only !== true || result.export_allowed !== false || result.task_id !== task.task_id || result.source_task_id !== currentCase.value?.segmentation_task_id || result.case_id !== currentCase.value?.case_id) throw new Error('观察预览与当前分割不一致，请刷新病例。')
    surface.value = result
  } catch (error) {
    if (mounted && token === generation && activeTask.value?.task_id === task.task_id) surfaceError.value = `三维观察预览加载失败：${errorMessage(error)}`
  } finally { if (token === generation && activeTask.value?.task_id === task.task_id) surfaceLoading.value = false }
}

async function loadCase(caseId) {
  const token = ++generation
  const previousSegmentation = currentCase.value?.segmentation_task_id
  loadingCase.value = true
  clearTimeout(timer)
  segmentation.value = null
  reconstruction.value = null
  clearSurface()
  activeTask.value = null
  try {
    const item = (await api.get(`/cases/${caseId}`)).data
    const taskIds = [item.segmentation_task_id, item.reconstruction_task_id, item.active_task_id, item.latest_task_id]
    const tasks = await Promise.all(taskIds.map(id => id ? api.get(`/tasks/${id}`).then(r => r.data) : null))
    if (!mounted || token !== generation) return
    const changed = currentCase.value?.case_id !== caseId
    currentCase.value = item
    segmentation.value = tasks[0]?.result || null
    reconstruction.value = tasks[1]?.result || null
    activeTask.value = tasks[2] || tasks[3] || tasks[1] || tasks[0]
    if (reconstruction.value) lod.value = reconstruction.value.manifest.default_lod
    if (changed || previousSegmentation !== item.segmentation_task_id) {
      currentZ.value = segmentation.value?.preview_z ?? Math.floor((item.geometry.shape[2] - 1) / 2)
    }
    if (changed) {
      logs.value = []
      localStorage.setItem('med3d-case', caseId)
      const url = new URL(window.location.href)
      url.searchParams.set('case', caseId)
      window.history.replaceState(null, '', url)
      if (tasks[0]) {
        const parameters = tasks[0].parameters
        method.value = parameters.method
        if (parameters.lower != null) lower.value = parameters.lower
        if (parameters.upper != null) upper.value = parameters.upper
        fillHoles.value = parameters.fill_holes
        largestOnly.value = parameters.keep_components === 1
        seedsText.value = JSON.stringify(parameters.seeds_ras_mm || [])
      }
      if (item.geometry.modality !== 'CT' && method.value === 'liver-ai') method.value = 'threshold'
    }
    if (tasks[2]) pollTask(tasks[2].task_id, token)
    else if (qualityFailure.value) void loadSurfacePreview(activeTask.value, token)
    connectionError.value = ''
  } catch (error) { if (token === generation) fail(error) }
  finally { if (token === generation) loadingCase.value = false }
}

function pollTask(taskId, token) {
  clearTimeout(timer)
  timer = setTimeout(async () => {
    if (!mounted || token !== generation) return
    try {
      const task = (await api.get(`/tasks/${taskId}`)).data
      if (!mounted || token !== generation) return
      activeTask.value = task
      connectionError.value = ''
      if (['PENDING', 'RUNNING'].includes(task.status)) return pollTask(taskId, token)
      addLog(`${task.kind === 'segmentation' ? '分割' : '重建'}：${task.status}`)
      if (task.error) ElMessage.error(taskErrorMessage(task))
      await loadCase(task.case_id)
      if (currentCase.value?.case_id === task.case_id) activeTask.value = task
      await refreshCases()
    } catch (error) {
      if (token !== generation) return
      connectionError.value = `任务状态连接中断，将继续重试：${errorMessage(error)}`
      pollTask(taskId, token)
    }
  }, 1200)
}

async function uploadCase(event) {
  const files = [...(event.target.files || [])]
  if (!files.length) return
  uploading.value = true
  try {
    const data = new FormData()
    files.forEach(file => data.append('files', file))
    data.append('upload_type', uploadType.value)
    data.append('modality', modality.value)
    if (seriesUid.value.trim()) data.append('series_uid', seriesUid.value.trim())
    const result = (await api.post('/cases', data)).data
    await refreshCases()
    await loadCase(result.case_id)
    addLog('影像上传与空间校验完成')
    ElMessage.success('新病例已创建')
  } catch (error) { fail(error) }
  finally { uploading.value = false; event.target.value = '' }
}

async function startSegmentation() {
  const caseId = currentCase.value.case_id, token = generation
  submitting.value = true
  try {
    const parameters = { method: method.value, fill_holes: fillHoles.value, keep_components: largestOnly.value ? 1 : null }
    if (method.value !== 'liver-ai') Object.assign(parameters, { lower: lower.value, upper: upper.value, label_name: 'target' })
    if (method.value === 'region-grow') parameters.seeds_ras_mm = JSON.parse(seedsText.value)
    const task = (await api.post(`/cases/${caseId}/segment`, parameters)).data
    if (token !== generation) return
    activeTask.value = task
    clearSurface()
    segmentation.value = null
    reconstruction.value = null
    currentCase.value.segmentation_task_id = null
    currentCase.value.reconstruction_task_id = null
    addLog(`分割任务已进入计算队列：${task.task_id.slice(0, 8)}`)
    pollTask(task.task_id, token)
  } catch (error) { fail(error) }
  finally { submitting.value = false }
}

async function startReconstruction() {
  const caseId = currentCase.value.case_id, token = generation
  submitting.value = true
  try {
    const task = (await api.post(`/cases/${caseId}/reconstruct`, { smoothing_iterations: smoothing.value })).data
    if (token !== generation) return
    activeTask.value = task
    clearSurface()
    reconstruction.value = null
    addLog('三维重建已进入计算队列')
    pollTask(task.task_id, token)
  } catch (error) { fail(error) }
  finally { submitting.value = false }
}

onMounted(async () => {
  try {
    capabilities.value = (await api.get('/capabilities')).data
    method.value = capabilities.value.liver_ai_ready ? 'liver-ai' : 'threshold'
    await refreshCases()
    const previous = localStorage.getItem('med3d-case')
    const requested = new URLSearchParams(window.location.search).get('case')
    const initial = cases.value.find(item => item.case_id === requested) || cases.value.find(item => item.case_id === previous) || cases.value[0]
    if (initial) await loadCase(initial.case_id)
  } catch (error) { connectionError.value = `无法连接后端：${errorMessage(error)}` }
})
onBeforeUnmount(() => { mounted = false; ++generation; clearTimeout(timer) })
</script>

<style>
:root { --el-color-primary: #4c9ac9; --el-color-success: #398c79; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Microsoft YaHei', sans-serif; color: #2c3e50; background: #f5f7f9; }
* { box-sizing: border-box; }
body { margin: 0; }
.app-container { padding: 24px 32px; max-width: 1700px; margin: 0 auto; min-height: 100vh; }
header { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding-bottom: 20px; border-bottom: 1px solid #dce5ec; margin-bottom: 24px; }
.logo { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.logo h1 { font-size: 24px; margin: 0; }
.badge { font-size: 12px; border-radius: 20px; color: white; background: #4c9ac9; padding: 5px 12px; }
.workspace-grid { display: grid; grid-template-columns: minmax(290px, 360px) minmax(0, 1fr); gap: 24px; }
aside, main { min-width: 0; }
.custom-card { border-radius: 8px; margin-bottom: 20px; }
.card-header { font-size: 15px; font-weight: 600; border-left: 4px solid #4c9ac9; padding-left: 10px; }
label:not(.el-checkbox):not(.el-switch) { display: block; font-size: 13px; margin: 14px 0 7px; }
.el-select, .el-input-number { width: 100%; }
.form-row { display: flex; gap: 12px; flex-wrap: wrap; }
.form-row > div { flex: 1; min-width: 110px; }
.action-btn { width: 100%; height: 42px; margin: 16px 0 0 !important; }
.upload-control { position: relative; border: 1px dashed #4c9ac9; border-radius: 6px; padding: 13px; text-align: center; background: #f0f7fc; color: #3179a6; }
.upload-control input { position: absolute; opacity: 0; inset: 0; width: 100%; height: 100%; cursor: pointer; }
.hint { font-size: 12px; line-height: 1.7; color: #66788b; overflow-wrap: anywhere; }
.stat-box { display: flex; flex-wrap: wrap; gap: 20px; }
.stat-box span { font-size: 12px; color: #66788b; }
.stat-box strong { display: block; font-size: 24px; margin-top: 6px; color: #3179a6; }
.stat-box small { font-size: 12px; }
.log-container { max-height: 180px; overflow-y: auto; font-size: 12px; line-height: 1.7; overflow-wrap: anywhere; }
time { color: #8091a2; }
.slice-toolbar, .render-controls { display: flex; align-items: center; flex-wrap: wrap; gap: 16px; font-size: 13px; }
.window-controls { max-width: 380px; margin-bottom: 16px; }
.img-container { display: grid; place-items: center; min-height: 260px; background: #111820; border-radius: 8px; overflow: hidden; }
.img-container img { display: block; width: 100%; height: 360px; max-height: 420px; object-fit: contain; }
.render-controls { margin-bottom: 16px; }
.render-controls .el-select { width: 95px; }
.render-controls .el-slider { width: 120px; }
.quality-panel { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }
.download-row { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 16px; }
.download-row a { text-decoration: none; color: #276d98; font-size: 13px; border: 1px solid #b4d4e7; padding: 9px 14px; border-radius: 6px; }
.error-text { color: #b23b36; font-size: 13px; }
.dark-mode { background: #121820; color: #e2e8f0; --el-bg-color: #1a222c; --el-fill-color-blank: #1a222c; --el-text-color-primary: #e2e8f0; --el-text-color-regular: #cbd5e1; --el-border-color: #3a4b5d; --el-border-color-light: #3a4b5d; --el-border-color-lighter: #3a4b5d; }
.dark-mode .custom-card { background: #1a222c; color: #e2e8f0; border-color: #3a4b5d; }
.dark-mode .hint, .dark-mode .stat-box span { color: #a8bbcd; }
.dark-mode .upload-control { background: #223344; color: #b4d4e7; }
.dark-mode .download-row a, .dark-mode .stat-box strong { color: #8fc4e5; }
@media (max-width: 850px) { .app-container { padding: 16px; } .workspace-grid { grid-template-columns: 1fr; gap: 0; } header { align-items: flex-start; flex-direction: column; } .logo h1 { font-size: 21px; } }
</style>
