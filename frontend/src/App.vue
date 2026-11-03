<template>
  <main class="app-container" :class="{ 'dark-mode': isDark }">
    <header>
      <h1>MedRecon 医学影像分割与重建平台</h1>

      <div class="toolbar">
        <el-tag :type="datasetLabel.type">
          {{ datasetLabel.text }}
        </el-tag>
        <el-switch v-model="isDark" active-text="暗黑模式" />
      </div>
    </header>

    <el-alert
      title="联调演示：当前 nnunet 接口实际使用 Otsu，不是真实 AI；重建输出为 RAS/mm，预览质检不代表已完成打印用途验证。"
      type="warning"
      :closable="false"
    />

    <div class="layout">
      <section>
        <el-card>
          <template #header>
            影像导入与算法调用
          </template>

          <label>数据格式</label>
          <el-select v-model="uploadType" :disabled="busy">
            <el-option
              label="NIfTI (.nii / .nii.gz)"
              value="nifti"
            />
            <el-option
              label="DICOM 文件夹"
              value="dicom"
            />
          </el-select>

          <label>数据溯源声明（非独立核验）</label>
          <el-select v-model="dataSource" :disabled="busy">
            <el-option
              label="未知 / 自动提示"
              value="unknown"
            />
            <el-option
              label="真实影像（用户声明）"
              value="real"
            />
            <el-option
              label="合成测试数据"
              value="synthetic"
            />
          </el-select>

          <label>现有服务算法</label>
          <el-select v-model="algorithm" :disabled="busy">
            <el-option
              label="Otsu 演示（原 nnunet 参数）"
              value="nnunet"
            />
            <el-option
              label="HU > 300 阈值"
              value="threshold"
            />
            <el-option
              label="阈值占位（原 region 参数）"
              value="region"
            />
          </el-select>

          <input
            ref="fileInputRef"
            type="file"
            :disabled="busy"
            :accept="uploadType === 'nifti' ? '.nii,.nii.gz' : undefined"
            :webkitdirectory="uploadType === 'dicom' ? true : undefined"
            :multiple="uploadType === 'dicom'"
            @change="handleFileUpload"
          />

          <el-progress
            v-if="loading.upload"
            :percentage="uploadProgress"
            :indeterminate="uploadIndeterminate"
          />

          <small v-if="loading.upload">
            {{
              uploadProgress === 100
                ? '传输完成，后端正在校验影像…'
                : '正在传输影像…'
            }}
          </small>

          <div class="actions">
            <el-button
              type="primary"
              :disabled="busy || !state.input"
              :loading="loading.segment"
              @click="startSegment"
            >
              执行分割
            </el-button>

            <el-button
              :disabled="busy || !maskReady"
              @click="fetchVolume"
            >
              计算体积
            </el-button>
          </div>

          <label>目标标签（已有掩膜；不是自动多器官 AI）</label>
          <el-input-number v-model="targetLabel" :min="1" :max="255" :disabled="busy" />

          <div class="actions">
            <el-button
              :disabled="busy || !maskReady"
              @click="runTissues"
            >
              多组织分离
            </el-button>

            <el-button
              :disabled="busy || !maskReady"
              @click="runCenterline"
            >
              管状结构中心线
            </el-button>
          </div>

          <el-checkbox v-model="largestComponent" :disabled="busy">中心线仅保留最大连通分量</el-checkbox>
          <p v-if="centerlineResult">
            中心线：{{ centerlineResult.voxel_count }} 节点，{{ centerlineResult.branches.length }} 条分支，
            图总长 {{ centerlineResult.total_graph_length_mm.toFixed(2) }} mm。
            <small>{{ centerlineResult.warnings.join('；') }}</small>
          </p>
          <p v-for="tissue in tissueModels" :key="tissue.label_id">
            {{ tissue.name }}（标签 {{ tissue.label_id }}）
            {{ tissue.volume_mm3.toFixed(2) }} mm³
            <el-button @click="download(`${API}${tissue.url}`, `label_${tissue.label_id}.stl`)">下载</el-button>
            <el-button @click="download(`${API}${tissue.mask_url}`, `label_${tissue.label_id}.nii.gz`)">独立掩膜</el-button>
            <el-button @click="download(`${API}${tissue.manifest_url}`, `label_${tissue.label_id}_manifest.json`)">质检清单</el-button>
          </p>

          <p>
            输入来源：
            {{ provenanceText(state.input?.provenance) }}
          </p>
          <p>
            当前成果来源：
            {{ provenanceText(state.mask?.provenance) }}
          </p>

          <el-alert
            v-if="state.mask_from_previous_input"
            title="当前掩膜来自旧输入；新输入尚未成功分割，旧成果已保留。"
            type="warning"
            :closable="false"
          />
        </el-card>

        <el-card>
          <template #header>
            体积统计与平台日志
          </template>

          <p>
            体积：{{ volumeData?.volume_ml ?? '--' }} mL
          </p>
          <p>
            体素数：{{ volumeData?.voxels ?? '--' }}
          </p>

          <el-timeline class="logs">
            <el-timeline-item
              v-for="log in logs"
              :key="log.id"
              :timestamp="log.time"
              :type="log.type"
            >
              {{ log.message }}
            </el-timeline-item>
          </el-timeline>
        </el-card>
      </section>

      <section>
        <el-card v-if="maskReady">
          <template #header>
            二维切片与 M3 物理坐标修正
          </template>

          <p>
            Z 切片索引：{{ currentZ }} / {{ maxZ }}
            （不是物理 Z 坐标）
          </p>

          <el-slider
            v-model="currentZ"
            :min="0"
            :max="maxZ"
            :disabled="busy || maxZ === 0"
          />

          <div class="slice">
            <img
              :src="previewUrl"
              alt="掩膜切片，点击选取修正中心"
              @click="pickSlicePoint"
            />
            <svg v-if="polygonMode" class="polygon-overlay"
              :viewBox="`0 0 ${state.mask.metadata.shape[0]} ${state.mask.metadata.shape[1]}`"
              preserveAspectRatio="none">
              <polyline :points="polygonDisplayPoints" :fill="polygonPoints.length >= 3 ? '#22c55e33' : 'none'"
                stroke="#22c55e" stroke-width="2" vector-effect="non-scaling-stroke" />
              <circle v-for="(point, index) in polygonPoints" :key="index"
                :cx="point[0] + 0.5" :cy="state.mask.metadata.shape[1] - point[1] - 0.5"
                :r="Math.max(...state.mask.metadata.shape.slice(0, 2)) / 100"
                fill="#fbbf24" class="polygon-vertex"
                @pointerdown.stop.prevent="startVertexDrag($event, index)" />
            </svg>
          </div>

          <p>
            点击切片选取中心，或直接填写 RAS 坐标（mm）。
          </p>

          <div class="edit-controls">
            <label
              v-for="axis in ['x', 'y', 'z']"
              :key="axis"
            >
              {{ axis.toUpperCase() }} (mm)

              <el-input-number
                v-model="editPoint[axis]"
                :precision="2"
                :step="1"
                :disabled="busy"
              />
            </label>

            <label>
              半径 (mm)
              <el-input-number
                v-model="editRadius"
                :min="0.1"
                :max="50"
                :step="0.5"
                :disabled="busy"
              />
            </label>
          </div>

          <div class="actions">
            <el-button
              :disabled="busy"
              @click="doEdit('brush')"
            >
              画笔
            </el-button>

            <el-button
              type="danger"
              :disabled="busy"
              @click="doEdit('erase')"
            >
              擦除
            </el-button>

            <el-button
              type="success"
              :disabled="busy"
              @click="doEdit('fill')"
            >
              局部填充
            </el-button>
          </div>

          <el-switch v-model="polygonMode" :disabled="busy" active-text="多边形圈选（点击添加，拖动顶点调整）" />
          <p>已选 {{ polygonPoints.length }} 个顶点（绑定当前 Z 切片，切片变化时清空）</p>
          <el-button :disabled="busy || !polygonPoints.length" @click="polygonPoints.pop()">撤销顶点</el-button>
          <el-button :disabled="busy" @click="polygonPoints = []">清空顶点</el-button>
          <el-button :disabled="busy || polygonPoints.length < 3" @click="submitPolygon('fill')">多边形填充</el-button>
          <el-button :disabled="busy || polygonPoints.length < 3" @click="submitPolygon('erase')">多边形擦除</el-button>

          <small>
            画笔与局部填充均为球形区域置标签1；
            不是连通域填充或 AI 算法。
            每次修正保存独立版本。
          </small>
        </el-card>

        <el-card>
          <template #header>
            Three.js WebGL 三维查看
          </template>

          <el-button
            type="primary"
            :disabled="busy || !maskReady"
            :loading="loading.reconstruct"
            @click="build3D"
          >
            调用三维重建服务
          </el-button>

          <el-alert
            v-if="state.mesh_stale"
            title="此模型来自旧掩膜，已保留；请重新重建以同步修正。"
            type="warning"
            :closable="false"
          />

          <template v-if="meshGenerated">
            <div class="toolbar">
              <span>透明度</span>

              <el-slider
                v-model="opacity"
                :min="0.1"
                :max="1"
                :step="0.1"
                class="opacity"
              />

              <el-switch
                v-model="wireframe"
                active-text="线框"
              />
            </div>

            <MeshViewer
              :key="meshKey"
              ref="meshViewerRef"
              :src="meshUrl"
              :opacity="opacity"
              :wireframe="wireframe"
              @error="showError"
            />

            <div class="actions">
              <el-tag>
                面片数：{{ state.mesh.faces ?? '未记录' }}
              </el-tag>

              <el-tag
                :type="
                  state.mesh.is_watertight === true
                    ? 'success'
                    : 'warning'
                "
              >
                水密性：
                {{
                  state.mesh.is_watertight == null
                    ? '未检查'
                    : state.mesh.is_watertight
                      ? '闭合'
                      : '未闭合'
                }}
              </el-tag>

              <el-tag type="info">
                法向 / 完整质检：未核验
              </el-tag>
            </div>

            <p>
              {{
                state.mesh.warning
                  || '旧模型的单位与空间未经核验'
              }}
            </p>

            <p>
              模型来源：
              {{ provenanceText(state.mesh.provenance) }}
            </p>

            <div class="actions">
              <el-button
                @click="download(meshUrl, 'model_mid.stl')"
              >
                下载 STL（演示）
              </el-button>

              <el-tooltip content="后续版本支持">
                <span>
                  <el-button disabled>
                    导出实体(STEP/IGS)
                  </el-button>
                </span>
              </el-tooltip>

              <el-button
                @click="download(manifestUrl, 'manifest.json')"
              >
                下载清单
              </el-button>

              <el-button
                :disabled="
                  busy
                    || state.mesh_stale
                    || state.mesh.mask_id !== state.mask?.id
                "
                @click="generateReport"
              >
                生成报告
              </el-button>
            </div>
            <label>基础网格编辑：索引取自拓扑 JSON（不是 STL 原始顶点顺序）</label>
            <el-button @click="fetchTopology">下载拓扑 JSON</el-button>
            <el-input v-model="meshEditJson" type="textarea" :rows="4" />
            <el-button :disabled="busy" @click="submitMeshEdit">提交网格编辑并质检</el-button>
            <small>支持 vertex_indices + translation_ras_mm、face_indices + remove_faces、merge_tolerance。开洞等不合格操作将拒绝发布。</small>
          </template>

          <el-empty
            v-else
            description="尚无三维模型；任务失败时不会删除旧成果"
          />
        </el-card>
      </section>
    </div>
  </main>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import axios from 'axios'
import { ElMessage } from 'element-plus'
import MeshViewer from './components/MeshViewer.vue'

const API = (
  import.meta.env.VITE_API_BASE_URL
    || 'http://127.0.0.1:8000'
).replace(/\/$/, '')

const api = axios.create({
  baseURL: `${API}/api`,
})

const state = ref({
  input: null,
  mask: null,
  mesh: null,
})

const isDark = ref(false)
const uploadType = ref('nifti')
const dataSource = ref('unknown')
const algorithm = ref('nnunet')
const targetLabel = ref(1)
const tissueModels = ref([])
const centerlineResult = ref(null)
const largestComponent = ref(false)
const polygonMode = ref(false)
const polygonPoints = ref([])
const meshEditJson = ref('{"vertex_indices": [], "translation_ras_mm": [0, 0, 0]}')
const currentZ = ref(0)
watch(currentZ, () => { polygonPoints.value = [] })
const polygonDisplayPoints = computed(() => {
  const height = state.value.mask?.metadata?.shape?.[1] || 1
  const points = polygonPoints.value.map(([x, y]) => `${x + 0.5},${height - y - 0.5}`)
  if (points.length >= 3) points.push(points[0])
  return points.join(' ')
})

const opacity = ref(1)
const wireframe = ref(false)
const volumeData = ref(null)

const fileInputRef = ref(null)
const meshViewerRef = ref(null)

// 保留强制刷新机制。
const meshKey = ref(0)

const logs = ref([])
const uploadProgress = ref(0)
const uploadIndeterminate = ref(false)

const editPoint = reactive({
  x: 0,
  y: 0,
  z: 0,
})
const editRadius = ref(5)

const loading = reactive({
  init: true,
  upload: false,
  segment: false,
  edit: false,
  reconstruct: false,
  report: false,
  volume: false,
  placeholder: false,
  tissues: false,
  centerline: false,
})

const busy = computed(
  () => Object.values(loading).some(Boolean),
)

const maskReady = computed(
  () => Boolean(state.value.mask),
)

const meshGenerated = computed(
  () => Boolean(state.value.mesh),
)

const maxZ = computed(
  () => Math.max(
    0,
    (state.value.mask?.metadata?.shape?.[2] || 1) - 1,
  ),
)

const previewUrl = computed(
  () => (
    `${API}/api/preview`
      + `?z=${currentZ.value}`
      + `&v=${state.value.mask?.id || ''}`
  ),
)

const meshUrl = computed(
  () => (
    state.value.mesh
      ? `${API}${state.value.mesh.url}`
      : ''
  ),
)

const manifestUrl = computed(
  () => (
    `${API}${state.value.mesh?.manifest_url || '/api/download_manifest'}`
  ),
)

const provenanceText = (provenance) => {
  if (!provenance) return '未加载'

  const names = {
    real: '真实影像',
    synthetic: '合成数据',
    unknown: '来源待核验',
  }

  return (
    `${names[provenance.kind] || '来源待核验'}`
      + ` · ${provenance.basis || '未核验'}`
  )
}

// 标签优先反映当前显示的掩膜成果，而不是刚选择但尚未上传的文件。
const datasetLabel = computed(() => {
  const provenance = (
    state.value.mask?.provenance
      || state.value.input?.provenance
  )

  return {
    text: provenanceText(provenance),
    type: (
      provenance?.kind === 'synthetic'
        ? 'warning'
        : provenance?.kind === 'real'
          ? 'success'
          : 'info'
    ),
  }
})

let logId = 0

function addLog(message, type = 'primary') {
  logs.value.unshift({
    id: ++logId,
    time: new Date().toLocaleTimeString(),
    message,
    type,
  })

  logs.value = logs.value.slice(0, 60)
}

function showError(error) {
  const message = (
    typeof error === 'string'
      ? error
      : error.response?.data?.message
        || error.message
        || '请求失败'
  )

  ElMessage.error(message)

  addLog(
    `${message}；旧成果保持不变`,
    'danger',
  )
}

function result(response) {
  if (response.data?.code !== 0) {
    throw new Error(
      response.data?.message || '响应格式不符合约定',
    )
  }

  return response.data.data
}

function setWorldPoint(index) {
  const affine = state.value.mask?.metadata?.affine
  if (!affine) return

  ;['x', 'y', 'z'].forEach((key, row) => {
    const value = (
      affine[row][3]
        + index.reduce(
          (sum, coordinate, col) => (
            sum + affine[row][col] * coordinate
          ),
          0,
        )
    )

    editPoint[key] = Number(value.toFixed(2))
  })
}

function applyState(next) {
  const oldMask = state.value.mask?.id
  const oldMesh = state.value.mesh?.id

  state.value = next

  if (oldMask !== next.mask?.id) {
    polygonPoints.value = []
    tissueModels.value = []
    centerlineResult.value = null
    volumeData.value = null
    currentZ.value = Math.floor(maxZ.value / 2)

    const shape = next.mask?.metadata?.shape

    if (shape) {
      setWorldPoint([
        (shape[0] - 1) / 2,
        (shape[1] - 1) / 2,
        currentZ.value,
      ])
    }
  }

  if (oldMesh !== next.mesh?.id) {
    // 强制销毁旧 WebGL 组件并重新加载。
    meshKey.value++
  }
}

async function run(key, action) {
  if (busy.value) return

  loading[key] = true

  try {
    await action()
  } catch (error) {
    showError(error)
  } finally {
    loading[key] = false
  }
}

async function handleFileUpload(event) {
  const files = Array.from(event.target.files || [])

  if (!files.length || busy.value) return

  uploadProgress.value = 0
  uploadIndeterminate.value = true

  await run('upload', async () => {
    const form = new FormData()

    files.forEach((file) => {
      form.append('files', file)
    })

    form.append('uploadType', uploadType.value)
    form.append('dataSource', dataSource.value)

    const response = await api.post(
      '/upload',
      form,
      {
        // 保留大文件上传进度。
        // 不手动设置 multipart Content-Type，由浏览器生成 boundary。
        onUploadProgress(event) {
          uploadIndeterminate.value = !event.total

          if (event.total) {
            uploadProgress.value = Math.min(
              100,
              Math.round(
                event.loaded / event.total * 100,
              ),
            )
          }
        },
      },
    )

    // 只有上传及服务端校验成功后才更新来源标签和输入引用。
    applyState(result(response))

    ElMessage.success(
      '上传与校验成功，旧成果仍然保留',
    )

    addLog(
      '输入版本已更新',
      'success',
    )
  })

  event.target.value = ''
}

const startSegment = () => run(
  'segment',
  async () => {
    const response = await api.post(
      '/segment',
      null,
      {
        params: {
          algorithm: algorithm.value,
        },
      },
    )

    applyState(result(response))

    addLog(
      '分割成功，已切换掩膜版本',
      'success',
    )
  },
)

const fetchVolume = () => run(
  'volume',
  async () => {
    volumeData.value = result(
      await api.get('/volume'),
    )

    addLog(
      `体积 ${volumeData.value.volume_ml} mL`,
      'success',
    )
  },
)

function sliceCoordinates(event, bounds) {
  const shape = state.value.mask.metadata.shape

  const x = Math.min(
    shape[0] - 1,
    Math.max(
      0,
      Math.floor(
        (event.clientX - bounds.left)
          / bounds.width
          * shape[0],
      ),
    ),
  )

  const y = Math.min(
    shape[1] - 1,
    Math.max(
      0,
      shape[1] - 1 - Math.floor(
        (event.clientY - bounds.top)
          / bounds.height
          * shape[1],
      ),
    ),
  )

  return [x, y]
}

function startVertexDrag(event, index) {
  if (busy.value) return
  const target = event.currentTarget
  const bounds = target.ownerSVGElement.getBoundingClientRect()
  target.setPointerCapture(event.pointerId)
  const move = (next) => { polygonPoints.value[index] = sliceCoordinates(next, bounds) }
  const stop = () => {
    target.removeEventListener('pointermove', move)
    target.removeEventListener('pointerup', stop)
    target.removeEventListener('pointercancel', stop)
  }
  target.addEventListener('pointermove', move)
  target.addEventListener('pointerup', stop)
  target.addEventListener('pointercancel', stop)
}

function pickSlicePoint(event) {
  if (busy.value) return
  const [x, y] = sliceCoordinates(event, event.currentTarget.getBoundingClientRect())
  if (polygonMode.value) {
    if (polygonPoints.value.some(([px, py]) => px === x && py === y)) return
    if (polygonPoints.value.length >= 1000) return
    polygonPoints.value.push([x, y])
  }
  setWorldPoint([
    x,
    y,
    currentZ.value,
  ])
}

const doEdit = (action) => run(
  'edit',
  async () => {
    const slice = currentZ.value

    const response = await api.post(
      '/mask/edit',
      {
        ...editPoint,
        radius: editRadius.value,
        action,
        mask_version: state.value.mask.id,
      },
    )

    applyState(result(response))
    currentZ.value = Math.min(slice, maxZ.value)

    addLog(
      `${action} 修正成功（RAS mm），已保存新掩膜版本`,
      'success',
    )
  },
)

const build3D = () => run(
  'reconstruct',
  async () => {
    applyState(
      result(
        await api.post(`/reconstruct?label_id=${targetLabel.value}`),
      ),
    )

    addLog(
      '模型版本已更新，meshKey 强制刷新',
      'success',
    )
  },
)

const runTissues = () => run(
  'tissues',
  async () => {
    const data = result(await api.post('/multi-organ', { mask_version: state.value.mask.id }))
    tissueModels.value = data.models
    addLog(`已分离 ${data.models.length} 个已有标签；不是自动 AI 分割`, 'success')
  },
)

const runCenterline = () => run('centerline', async () => {
  const data = result(await api.post('/centerline', {
    mask_version: state.value.mask.id, label_id: targetLabel.value,
    keep_components: largestComponent.value ? 1 : null,
  }))
  centerlineResult.value = data.result
  addLog(`中心线骨架：${data.result.voxel_count} 个节点，${data.result.edges.length} 条边`, 'success')
  await download(`${API}${data.url}`, 'centerline.json')
})

const submitPolygon = (action) => run('edit', async () => {
  const slice = currentZ.value
  const data = result(await api.post('/mask/polygon', {
    mask_version: state.value.mask.id, slice_index: slice,
    points_xy: polygonPoints.value, action, label_id: targetLabel.value,
  }))
  applyState(data)
  currentZ.value = slice
  polygonPoints.value = []
  addLog('多边形修正已保存为新掩膜版本', 'success')
})

const fetchTopology = () => run('placeholder', async () => {
  await download(`${API}/api/mesh/topology`, 'mesh_topology.json')
})

const submitMeshEdit = () => run('edit', async () => {
  applyState(result(await api.post('/mesh/edit', {
    ...JSON.parse(meshEditJson.value), mesh_version: state.value.mesh.id,
  })))
  addLog('网格编辑通过预览质检并保存新版本；未验证自相交', 'success')
})

async function download(url, filename) {
  try {
    const response = await axios.get(
      url,
      {
        responseType: 'blob',
      },
    )

    const href = URL.createObjectURL(response.data)
    const link = document.createElement('a')

    link.href = href
    link.download = filename

    document.body.appendChild(link)
    link.click()
    link.remove()

    setTimeout(
      () => URL.revokeObjectURL(href),
      1000,
    )
  } catch (error) {
    if (error.response?.data instanceof Blob) {
      try {
        const text = await error.response.data.text()
        error.message = JSON.parse(text).message
      } catch {
        // 非 JSON 下载错误，保留原始错误信息。
      }
    }

    showError(error)
  }
}

const generateReport = () => run(
  'report',
  async () => {
    const screenshot = (
      meshViewerRef.value?.getScreenshot()
    )

    const data = result(
      await api.post(
        '/report',
        {
          screenshot_base64: screenshot || null,
        },
      ),
    )

    await download(
      `${API}${data.url}`,
      'MedRecon_Report.docx',
    )

    addLog(
      '演示报告已生成',
      'success',
    )
  },
)

onMounted(async () => {
  try {
    applyState(
      result(
        await api.get('/state'),
      ),
    )

    addLog(
      '平台状态恢复完成',
      'success',
    )
  } catch (error) {
    showError(error)
  } finally {
    loading.init = false
  }
})
</script>

<style>
* {
  box-sizing: border-box;
}

body {
  margin: 0;
  font-family: 'Microsoft YaHei', sans-serif;
  background: #f3f6fa;
}

.app-container {
  min-height: 100vh;
  padding: 24px;
  color: #334155;
}

header,
.toolbar,
.actions,
.edit-controls {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

header {
  justify-content: space-between;
  margin-bottom: 20px;
}

h1 {
  font-size: 23px;
  margin: 0;
}

.layout {
  display: grid;
  grid-template-columns:
    minmax(300px, 1fr)
    minmax(0, 2fr);
  gap: 20px;
  margin-top: 20px;
}

section {
  min-width: 0;
}

.el-card {
  margin-bottom: 20px;
  border-radius: 10px;
}

label {
  display: block;
  margin: 12px 0 6px;
  font-size: 13px;
}

.el-select {
  width: 100%;
}

input[type=file] {
  display: block;
  max-width: 100%;
  margin: 18px 0;
}

.actions {
  margin: 16px 0;
}

.actions .el-button {
  margin-left: 0;
}

.toolbar {
  margin: 16px 0;
}

.opacity {
  width: 140px;
}

.slice {
  position: relative;
  background: #111;
  text-align: center;
}

.polygon-overlay {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}

.polygon-vertex {
  pointer-events: auto;
  cursor: move;
  touch-action: none;
}

.slice img {
  display: block;
  width: 100%;
  height: auto;
  cursor: crosshair;
  image-rendering: pixelated;
}

.edit-controls label {
  max-width: 190px;
}

.logs {
  max-height: 320px;
  overflow-y: auto;
  margin-top: 24px;
}

small,
p {
  font-size: 13px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.dark-mode {
  background: #121820;
  color: #e2e8f0;
  --el-bg-color: #1a222c;
  --el-fill-color-blank: #1a222c;
  --el-text-color-primary: #e2e8f0;
  --el-text-color-regular: #cbd5e1;
  --el-border-color: #475569;
}

.dark-mode .el-card {
  background: #1a222c;
  color: #e2e8f0;
  border-color: #334155;
}

@media (max-width: 950px) {
  .layout {
    grid-template-columns: 1fr;
  }

  .app-container {
    padding: 12px;
  }
}
</style>
