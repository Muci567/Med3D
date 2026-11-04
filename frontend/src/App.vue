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
    <el-alert v-if="state.mask_from_previous_input" class="persistent-warning"
      title="当前掩膜来自旧输入；新输入尚未成功分割，旧成果已保留。"
      type="warning" :closable="false" />

    <div class="layout">
      <section class="control-panel" aria-label="影像处理操作面板">
        <div class="column-title">工作台控制台 <span>版本化处理</span></div>
        <el-collapse :model-value="['01', '02']" class="console-collapse">
        <el-collapse-item name="01">
          <template #title>
            <span class="section-number">01</span> 影像导入
          </template>

          <el-form label-position="top" class="panel-form">
          <el-form-item label="数据格式">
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

          </el-form-item>
          <el-form-item label="数据溯源声明（非独立核验）">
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

          </el-form-item>
          </el-form>
          <input ref="fileInputRef" class="file-input" type="file" :disabled="busy"
            :accept="uploadType === 'nifti' ? '.nii,.nii.gz' : undefined"
            :webkitdirectory="uploadType === 'dicom' ? true : undefined"
            :multiple="uploadType === 'dicom'" @change="handleFileUpload" />
          <el-button class="full-width" type="primary" plain :disabled="busy" :loading="loading.upload"
            @click="fileInputRef?.click()">{{ uploadType === 'dicom' ? '选择 DICOM 文件夹' : '选择并上传影像' }}</el-button>
          <el-progress v-if="loading.upload" :percentage="uploadProgress" :indeterminate="uploadIndeterminate" />
          <small v-if="loading.upload">{{ uploadProgress === 100 ? '影像校验中…' : '影像上传中…' }}</small>
          <p class="muted">原始影像只读保存；上传新影像不会删除已有成果。</p>
        </el-collapse-item>

        <el-collapse-item name="02">
          <template #title><span class="section-number">02</span> 分割参数 · 多学科</template>
          <el-form label-position="top" class="panel-form">
            <el-form-item label="多学科目标组织">
              <el-select v-model="organType" :disabled="busy">
                <el-option-group v-for="group in disciplineGroups" :key="group.name" :label="group.name">
                  <el-option v-for="item in group.items" :key="item.value" :label="item.label" :value="item.value" />
                </el-option-group>
              </el-select>
            </el-form-item>
            <el-form-item label="已有 Label ID（可选，例如 1,2）">
              <el-input v-model="tissueLabelIds" :disabled="busy" placeholder="须人工确认标签身份，不会自动识别器官" />
            </el-form-item>
          </el-form>
          <p class="muted">{{ disciplineHint }}</p>
          <el-checkbox v-model="allowComponents" :disabled="busy">显式启用几何连通域筛选（可能减少前景）</el-checkbox>
          <p v-if="allowComponents" class="muted">仅肺 / 肋骨 / 肌肉 / 血管支持此适配。数量预设不是解剖识别；将创建子掩膜版本，父版本仍保留。</p>
          <el-button class="full-width" :disabled="busy || !maskReady" :loading="loading.tissues" @click="runTissues">多组织分离 · 提取独立标签</el-button>
          <p class="muted">默认仅创建独立模型，不切换当前掩膜。未匹配返回 501，不清空成果。</p>
          <el-form label-position="top" class="panel-form">
          <el-form-item label="自动 / 半自动算法">
          <el-select v-model="algorithm" :disabled="busy">
            <el-option
              label="自动 · Otsu（非 AI）"
              value="nnunet"
            />
            <el-option
              label="半自动 · 固定阈值 > 300（CT HU 需确认）"
              value="threshold"
            />
            <el-option label="交互式 · 区域生长" value="region" />
            <el-option
              label="AI · 模型尚未接入"
              value="ai"
              disabled
            />
          </el-select>

          </el-form-item>
          </el-form>

          <template v-if="algorithm === 'region'">
            <div class="edit-controls">
              <el-input-number v-model="regionLower" :disabled="busy" />
              <el-input-number v-model="regionUpper" :disabled="busy" />
            </div>
            <p>2D 切片点击可添加 RAS 种子点：{{ seedPoints.length }} 个</p>
            <el-button :disabled="busy || !seedPoints.length" @click="seedPoints = []">清空种子点</el-button>
          </template>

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

        </el-collapse-item>
        <el-collapse-item name="manual">
          <template #title><span class="section-number">03</span> 手动编辑工具</template>
          <el-form label-position="top" class="panel-form">
            <el-form-item label="手动编辑工具">
              <el-radio-group v-model="polygonMode" :disabled="busy">
                <el-radio-button :value="false">物理坐标画笔</el-radio-button>
                <el-radio-button :value="true">多边形圈选</el-radio-button>
              </el-radio-group>
            </el-form-item>
          </el-form>
          <el-form label-position="top" class="panel-form">
            <el-form-item label="多边形目标 Label ID">
              <el-input-number v-model="targetLabel" :min="1" :max="255" :precision="0" :disabled="busy" />
            </el-form-item>
          </el-form>
          <small>在中间切片选点，使用下方坐标和蒙版编辑控件。球形画笔使用标签 1，多边形使用目标标签；每次提交生成新版本。</small>
        </el-collapse-item>

        <el-collapse-item name="03">
          <template #title><span class="section-number">04</span> 路径与高级功能</template>
          <el-divider content-position="left">管状结构与路径</el-divider>
          <el-form label-position="top" class="panel-form">
            <el-form-item label="目标结构（路径接口参数）">
              <el-select v-model="structureType" :disabled="busy">
                <el-option label="胸部 / 胸外气道" value="airway" />
                <el-option label="胸部血管" value="vessels" />
                <el-option label="肝胆胆管" value="bile_duct" />
                <el-option label="泌尿输尿管" value="ureter" />
              </el-select>
            </el-form-item>
            <el-form-item label="中心线 / 多边形目标标签">
              <el-input-number v-model="targetLabel" :min="1" :max="255" :precision="0" :disabled="busy" />
            </el-form-item>
          </el-form>
          <el-checkbox v-model="largestComponent" :disabled="busy">中心线仅保留最大连通分量</el-checkbox>
          <div class="actions">
            <el-button :loading="loading.centerline" @click="runCenterline">提取中心线</el-button>
            <el-button :loading="loading.path" @click="rebuildCenterlinePath">重建中心线路径</el-button>
          </div>
          <small>骨架可真实提取；路径重建接口目前预留，不生成路径文件。</small>
          <p v-if="centerlineResult">
            中心线：{{ centerlineResult.voxel_count }} 节点，{{ centerlineResult.branches.length }} 条分支，
            图总长 {{ centerlineResult.total_graph_length_mm.toFixed(2) }} mm。
            <small>{{ centerlineResult.warnings.join('；') }}</small>
          </p>
          <el-button v-if="centerlineUrl" @click="download(`${API}${centerlineUrl}`, 'centerline.json')">下载中心线 JSON（RAS/mm）</el-button>
          <p v-for="tissue in tissueModels" :key="tissue.label_id">
            {{ tissue.name }}（标签 {{ tissue.label_id }}）
            {{ tissue.volume_mm3.toFixed(2) }} mm³
            <el-button @click="download(`${API}${tissue.url}`, `label_${tissue.label_id}.stl`)">下载</el-button>
            <el-button @click="download(`${API}${tissue.mask_url}`, `label_${tissue.label_id}.nii.gz`)">独立掩膜</el-button>
            <el-button @click="download(`${API}${tissue.manifest_url}`, `label_${tissue.label_id}_manifest.json`)">质检清单</el-button>
          </p>

        </el-collapse-item>

        <el-collapse-item name="04">
          <template #title><span class="section-number">05</span> 导出与版本状态</template>
          <div class="actions export-grid">
            <el-button :disabled="!meshGenerated" @click="download(meshUrl, 'model_mid.stl')">下载面网格 STL</el-button>
            <el-button :disabled="!meshGenerated || busy" :loading="loading.solid" @click="requestSolidExport">导出实体(STEP/IGS)</el-button>
            <el-button disabled>导出体网格 · 待接入</el-button>
            <el-button :disabled="!meshGenerated" @click="download(manifestUrl, 'manifest.json')">下载质检清单</el-button>
          </div>
          <el-form label-position="top" class="panel-form">
            <el-form-item label="实体目标格式">
              <el-select v-model="solidFormat" :disabled="busy">
                <el-option label="STEP (.step)" value="step" />
                <el-option label="IGES (.igs)" value="igs" />
              </el-select>
            </el-form-item>
          </el-form>
          <small>实体导出尚未接入 CAD 内核，点击仅检查接口，不会下载伪造文件。体网格尚未接入。</small>
          <el-divider content-position="left">版本与来源</el-divider>
          <el-tag :type="datasetLabel.type">{{ datasetLabel.text }}</el-tag>
          <p>输入：{{ provenanceText(state.input?.provenance) }}</p>
          <p>掩膜版本：<code>{{ state.mask?.id || '未生成' }}</code></p>
          <p>模型版本：<code>{{ state.mesh?.id || '未生成' }}</code></p>

          <el-alert
            v-if="state.mask_from_previous_input"
            title="当前掩膜来自旧输入；新输入尚未成功分割，旧成果已保留。"
            type="warning"
            :closable="false"
          />
        </el-collapse-item>
        </el-collapse>
      </section>

      <section class="slice-column" aria-label="二维切片阅片">
        <el-card v-if="maskReady" class="slice-card" shadow="never">
          <template #header>
            2D 切片阅片 <span class="header-meta">RAS / mm</span>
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

          <div class="slice-stage">
          <div class="slice" :style="{
            '--slice-ratio': state.mask.metadata.shape[0] / state.mask.metadata.shape[1],
            width: `min(100%, calc(var(--slice-limit) * ${state.mask.metadata.shape[0] / state.mask.metadata.shape[1]}))`
          }">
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
          </div>

          <p>
            点击切片选取中心，或直接填写 RAS 坐标（mm）。
          </p>

          <el-divider content-position="left">手动蒙版编辑 · 每次提交创建新版本</el-divider>
          <el-form label-position="top" class="edit-controls">
            <el-form-item
              v-for="axis in ['x', 'y', 'z']"
              :key="axis"
              :label="`${axis.toUpperCase()} (mm)`"
            >

              <el-input-number
                v-model="editPoint[axis]"
                :precision="2"
                :step="1"
                :disabled="busy"
              />
            </el-form-item>

            <el-form-item label="半径 (mm)">
              <el-input-number
                v-model="editRadius"
                :min="0.1"
                :max="50"
                :step="0.5"
                :disabled="busy"
              />
            </el-form-item>
          </el-form>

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
          <div class="actions polygon-actions">
          <el-button :disabled="busy || !polygonPoints.length" @click="polygonPoints.pop()">撤销顶点</el-button>
          <el-button :disabled="busy" @click="polygonPoints = []">清空顶点</el-button>
          <el-button :disabled="busy || polygonPoints.length < 3" @click="submitPolygon('fill')">多边形填充</el-button>
          <el-button :disabled="busy || polygonPoints.length < 3" @click="submitPolygon('erase')">多边形擦除</el-button>
          </div>

          <small>
            画笔与局部填充均为球形区域置标签1；
            不是连通域填充或 AI 算法。
            每次修正保存独立版本。
          </small>
        </el-card>
        <el-card v-else class="slice-card" shadow="never">
          <template #header>2D 切片阅片 <span class="header-meta">等待掩膜</span></template>
          <el-empty description="导入影像并完成分割后，在此阅片和修正" />
        </el-card>
      </section>

      <section class="mesh-column" aria-label="三维模型查看">
        <el-card class="label-card" shadow="never">
          <template #header>标签（Label）列表 <span class="header-meta">显隐仅影响预览，不修改掩膜</span></template>
          <el-table :data="tissueModels" size="small" border max-height="180" empty-text="尚无独立标签；请完成多组织分离">
            <el-table-column label="显示" width="58">
              <template #default="{ row }"><el-checkbox :model-value="labelVisibility[row.label_id] !== false" :aria-label="`显示标签 ${row.label_id}`" @change="labelVisibility[row.label_id] = $event" /></template>
            </el-table-column>
            <el-table-column label="颜色" width="55"><template #default="{ row }"><span class="label-color" :style="{ background: row.color || '#88aacc' }" /></template></el-table-column>
            <el-table-column label="组织 / Label" min-width="120"><template #default="{ row }">{{ row.name }} / {{ row.label_id }}</template></el-table-column>
            <el-table-column label="体积 (mL)" width="100"><template #default="{ row }">{{ (Number(row.volume_mm3) / 1000).toFixed(3) }}</template></el-table-column>
          </el-table>
          <p class="muted">模型树在同一 3D 场景叠加显示；可独立调整颜色、透明度和显隐。取消勾选不删除组织。</p>
          <div class="tissue-previews">
            <MeshViewer v-if="visibleTissues.length" :models="visibleTissues.map(modelForViewer)" :centerline="centerlineResult" @error="showError" />
          </div>
        </el-card>
        <el-card class="mesh-card" shadow="never">
          <template #header>
            3D WebGL 查看 <span class="header-meta">独立交互视窗</span>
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
              :models="mainModels"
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

              <el-button :disabled="busy" @click="requestSolidExport">导出实体(STEP/IGS)</el-button>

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
            <el-collapse class="mesh-tools">
            <el-collapse-item title="基础网格编辑与质检" name="mesh-edit">
            <label>基础网格编辑：索引取自拓扑 JSON（不是 STL 原始顶点顺序）</label>
            <el-button @click="fetchTopology">下载拓扑 JSON</el-button>
            <el-input v-model="meshEditJson" type="textarea" :rows="4" />
            <el-button :disabled="busy" @click="submitMeshEdit">提交网格编辑并质检</el-button>
            <small>支持 vertex_indices + translation_ras_mm、face_indices + remove_faces、merge_tolerance。开洞等不合格操作将拒绝发布。</small>
            </el-collapse-item>
            </el-collapse>
          </template>

          <el-empty
            v-else
            description="尚无三维模型；任务失败时不会删除旧成果"
          />
        </el-card>
        <el-card v-if="centerlineResult" class="centerline-card" shadow="never">
          <template #header>中心线三维预览 · RAS / mm</template>
          <small>按真实 edges 绘制，不将无连接节点强行连线；只显示当前掩膜版本的结果。</small>
          <MeshViewer :centerline="centerlineResult" @error="showError" />
        </el-card>
      </section>
    </div>
    <footer class="status-footer" aria-label="体积统计与运行日志">
      <div class="volume-summary">
        <span class="status-caption">体积统计</span>
        <strong>{{ volumeData?.volume_ml ?? '--' }} <small>mL</small></strong>
        <span>体素数 {{ volumeData?.voxels ?? '--' }}</span>
      </div>
      <el-collapse class="footer-logs">
        <el-collapse-item name="logs">
          <template #title>
            <span>运行日志 · {{ logs.length }} 条</span>
            <span class="latest-log">{{ logs[0]?.message || '等待操作，已有成果安全保留' }}</span>
          </template>
          <el-timeline class="logs">
            <el-timeline-item v-for="log in logs" :key="log.id" :timestamp="log.time" :type="log.type">
              {{ log.message }}
            </el-timeline-item>
          </el-timeline>
        </el-collapse-item>
      </el-collapse>
    </footer>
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
const regionLower = ref(-500)
const regionUpper = ref(500)
const seedPoints = ref([])
const targetLabel = ref(1)
const organType = ref('lung_lobes')
const allowComponents = ref(false)
const labelVisibility = reactive({})
const disciplineGroups = [
  { name: '骨科 / 运动系统', items: [
    { value: 'bone', label: '骨 / 关节组织（阈值分割）' },
    { value: 'cartilage', label: '软骨（独立显示）' },
    { value: 'muscles', label: '肌肉（独立显示）' },
  ] },
  { name: '胸部 / 呼吸系统', items: [
    { value: 'lung_lobes', label: '肺（肺叶分离）' },
    { value: 'ribs', label: '肋骨（独立显示）' },
  ] },
  { name: '腹部 / 肝胆', items: [
    { value: 'liver', label: '肝脏（含 Couinaud 分段）' },
    { value: 'liver_couinaud', label: 'Couinaud 肝段（已有标签提取）' },
  ] },
  { name: '泌尿 / 生殖系统', items: [
    { value: 'kidneys', label: '肾脏（左右侧分离）' },
    { value: 'kidney_left', label: '左肾（已有标签提取）' },
    { value: 'kidney_right', label: '右肾（已有标签提取）' },
    { value: 'prostate', label: '前列腺（MR 工作流）' },
  ] },
  { name: '血管 / 神经 / 肿瘤', items: [
    { value: 'vessels', label: '血管（独立显示）' },
    { value: 'nerves', label: '神经（独立显示）' },
    { value: 'tumor', label: '肿瘤（独立显示）' },
  ] },
]
const disciplineHint = computed(() => {
  if (organType.value === 'bone') return '骨阈值使用现有固定 >300 服务，须确认 CT HU；阈值结果不代表关节或骨语义识别。'
  if (organType.value === 'prostate') return 'MR 可导入和手工编辑；MR 前列腺自动模型尚未接入，不可使用 CT HU 阈值。'
  return '提取已有语义标签或人工指定 Label ID；真实肺叶分离、Couinaud 分段与左右肾自动识别尚未接入。'
})
const visibleTissues = computed(() => tissueModels.value.filter((item) => labelVisibility[item.label_id] !== false))
const modelForViewer = (item) => ({ id: `tissue-${item.label_id}`, name: item.name, src: `${API}${item.url}`, color: item.color || '#88aacc', opacity: Number(item.opacity ?? opacity.value), visible: true })
const mainModels = computed(() => state.value.mesh ? [{ id: state.value.mesh.id, name: '主模型', src: meshUrl.value, color: '#88aacc', opacity: opacity.value, visible: true }] : [])
watch(organType, (value) => { algorithm.value = value === 'bone' ? 'threshold' : 'nnunet' })
const tissueLabelIds = ref('')
const structureType = ref('vessels')
const solidFormat = ref('step')
const tissueModels = ref([])
const centerlineResult = ref(null)
const centerlineUrl = ref('')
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
  path: false,
  solid: false,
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
      + `&hidden_labels=${tissueModels.value.filter((item) => labelVisibility[item.label_id] === false).map((item) => item.label_id).join(',')}`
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
    Object.keys(labelVisibility).forEach((key) => delete labelVisibility[key])
    polygonPoints.value = []
    tissueModels.value = []
    centerlineResult.value = null
    centerlineUrl.value = ''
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
    const response = await api.post('/segment', { algorithm: algorithm.value,
      lower: algorithm.value === 'region' ? regionLower.value : null,
      upper: algorithm.value === 'region' ? regionUpper.value : null,
      seeds_ras_mm: algorithm.value === 'region' ? seedPoints.value : [] })
    const task = await waitForTask(result(response).task_id, 'segment')
    applyState(task.result)

    addLog(
      '分割成功，已切换掩膜版本',
      'success',
    )
  },
)

async function waitForTask(taskId, label) {
  for (;;) {
    const data = result(await api.get(`/tasks/${taskId}`))
    addLog(`${label} 任务状态：${data.status}`, data.status === 'FAILURE' ? 'danger' : 'primary')
    if (data.status === 'SUCCESS') return data
    if (data.status === 'FAILURE') throw new Error(data.message || `${label} 任务失败`)
    await new Promise((resolve) => setTimeout(resolve, 800))
  }
}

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
  if (algorithm.value === 'region') {
    const affine = state.value.mask?.metadata?.affine
    if (affine) {
      seedPoints.value.push(['x', 'y', 'z'].map((_, row) => Number((affine[row][3] + affine[row][0] * x + affine[row][1] * y + affine[row][2] * currentZ.value).toFixed(3))))
    }
    return
  }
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
    const data = result(await api.post(`/reconstruct?label_id=${targetLabel.value}`))
    const task = await waitForTask(data.task_id, 'reconstruct')
    applyState(task.result)

    addLog(
      '模型版本已更新，meshKey 强制刷新',
      'success',
    )
  },
)

const runTissues = () => run(
  'tissues',
  async () => {
    const rawIds = tissueLabelIds.value.trim()
    const labelIds = rawIds ? rawIds.split(/[,，\s]+/).map(Number) : null
    if (labelIds && (labelIds.some((id) => !Number.isInteger(id) || id < 1 || id > 255) || new Set(labelIds).size !== labelIds.length)) {
      throw new Error('组织标签必须是 1–255 的不重复整数，以逗号分隔')
    }
    const data = result(await api.post('/multi-organ', {
      mask_version: state.value.mask?.id || '', organ_type: organType.value,
      label_ids: labelIds,
      allow_components: allowComponents.value,
    }))
    applyState(data.state)
    tissueModels.value = data.models
    Object.keys(labelVisibility).forEach((key) => delete labelVisibility[key])
    const labels = data.models.map((model) => model.label_id)
    if (!labels.includes(targetLabel.value)) targetLabel.value = labels[0] || 1
    addLog(`已提取 ${data.models.length} 个独立标签；默认不改变当前掩膜。${data.manifest.warning || '已有标签提取，不是自动 AI 分割'}`, 'success')
  },
)

const runCenterline = () => run('centerline', async () => {
  const data = result(await api.post('/centerline', {
    mask_version: state.value.mask?.id || '', label_id: targetLabel.value,
    keep_components: largestComponent.value ? 1 : null,
  }))
  centerlineResult.value = data.result
  centerlineUrl.value = data.url
  addLog(`中心线骨架：${data.result.voxel_count} 个节点，${data.result.edges.length} 条边`, 'success')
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

const rebuildCenterlinePath = () => run('path', async () => {
  const data = result(await api.post('/centerline/path', {
    mask_version: state.value.mask?.id || '', label_id: targetLabel.value,
    keep_components: largestComponent.value ? 1 : null,
    structure_type: structureType.value,
  }))
  centerlineResult.value = data.result
  centerlineUrl.value = data.url
  addLog(`路径重建完成：${data.result.edges?.length || 0} 条边`, 'success')
})

const requestSolidExport = () => run('solid', async () => {
  const response = await api.post('/export/step', {
    mesh_version: state.value.mesh?.id || '', format: solidFormat.value,
  }, { responseType: 'blob' })
  const blob = new Blob([response.data]); const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = `model.${solidFormat.value}`; link.click(); URL.revokeObjectURL(url)
  addLog(`${solidFormat.value.toUpperCase()} 文件已下载`, 'success')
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

    if (state.value.tissues && !state.value.tissues_stale) {
      tissueModels.value = state.value.tissues.models || []
    }
    if (state.value.centerline && !state.value.centerline_stale) {
      centerlineUrl.value = state.value.centerline.url
      centerlineResult.value = (await axios.get(`${API}${centerlineUrl.value}`)).data
    }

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
  background: #eef3f8;
}

.app-container {
  --el-color-primary: #326b96;
  --el-color-primary-light-3: #7098b5;
  --el-color-primary-light-5: #99b5ca;
  --el-color-primary-light-7: #c2d3df;
  --el-color-primary-light-9: #edf3f7;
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
    minmax(340px, 400px)
    minmax(0, 1fr);
  gap: 28px;
  margin-top: 20px;
}

section {
  min-width: 0;
}

.el-card {
  margin-bottom: 20px;
  border-radius: 10px;
}

.control-panel .el-card {
  border: 1px solid #dce5ee;
  box-shadow: 0 4px 18px #193b5b05;
}

.control-panel .el-card__header {
  padding: 18px 22px;
  font-weight: 600;
  color: #29465e;
  background: #f8fafc;
}

.control-panel .el-card__body { padding: 22px; }
.section-number { color: #6288a6; margin-right: 10px; font-variant-numeric: tabular-nums; }
.panel-form .el-form-item { margin-bottom: 18px; }
.panel-form .el-form-item__label { font-size: 12px; color: #60758a; padding-bottom: 8px; }
.panel-form .el-input-number, .full-width { width: 100%; }
.control-panel .actions { display: flex; gap: 10px; }
.control-panel .actions > .el-button { flex: 1 1 0; min-width: 0; height: 38px; padding: 8px; font-size: 12px; }
.control-panel .export-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
.control-panel .el-divider { margin: 26px 0 22px; }
.control-panel .el-divider__text { font-size: 12px; color: #60758a; }
.control-panel .el-checkbox { max-width: 100%; white-space: normal; }
.control-panel small, .muted { color: #718498; font-size: 12px; }
.control-panel code { font-size: 11px; color: #42647f; overflow-wrap: anywhere; }
input.file-input[type=file] { display: none; }
.edit-controls { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
.edit-controls .el-input-number { width: 100%; }
.polygon-actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
.polygon-actions .el-button { width: 100%; }
.dark-mode .control-panel .el-card__header { background: #202e3b; color: #d4e2ee; }
.dark-mode .panel-form .el-form-item__label, .dark-mode .control-panel small { color: #a9bdcf; }
.dark-mode .control-panel .el-card { border-color: #34495b; }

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

/* 桌面工作站：三栏各自滚动，2D 与 3D 视窗始终从同一高度开始。 */
.app-container {
  height: 100vh;
  height: 100dvh;
  min-height: 0;
  padding: 14px 18px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  overflow: hidden;
}
.app-container > header { flex: 0 0 auto; margin: 0; gap: 12px; }
.app-container h1 { font-size: 19px; letter-spacing: .3px; }
.app-container > header .toolbar { margin: 0; }
.app-container > .el-alert { flex: 0 0 auto; }
.app-container .el-tag { max-width: 100%; height: auto; min-height: 24px; white-space: normal; overflow-wrap: anywhere; }
.layout {
  flex: 1 1 0;
  min-height: 0;
  margin: 0;
  gap: 14px;
  grid-template-columns: minmax(250px, 25fr) minmax(0, 35fr) minmax(0, 40fr);
  align-items: stretch;
}
.layout > section { min-width: 0; min-height: 0; overflow: auto; scrollbar-gutter: stable; }
.control-panel { border: 1px solid #dce5ee; border-radius: 10px; background: #fff; }
.column-title { padding: 14px 16px; font-weight: 600; color: #29465e; border-bottom: 1px solid #e4ebf2; }
.column-title span { float: right; font-size: 11px; color: #7e93a6; font-weight: 400; }
.console-collapse { border: 0; --el-collapse-header-height: 48px; }
.console-collapse > .el-collapse-item > div > .el-collapse-item__header { padding: 0 16px; background: #f8fafc; font-weight: 600; }
.console-collapse .el-collapse-item__content { padding: 16px; }
.console-collapse .panel-form .el-form-item { margin-bottom: 12px; }
.console-collapse .el-form-item__label { margin: 0; line-height: 1.5; }
.console-collapse .el-divider { margin: 20px 0; }
.console-collapse p { margin: 8px 0; }
.control-panel .el-radio-group { display: flex; flex-wrap: wrap; gap: 6px; }
.control-panel .el-radio-button__inner { padding: 8px; border: 1px solid var(--el-border-color); border-radius: 4px; font-size: 12px; }
.control-panel .el-checkbox { height: auto; margin: 8px 0; }
.control-panel .el-checkbox__label { white-space: normal; line-height: 1.5; }
.control-panel .actions > .el-button { white-space: normal; height: auto; min-height: 36px; }
.layout .el-card { margin-bottom: 12px; border: 1px solid #dce5ee; box-shadow: none; }
.layout .el-card__header { padding: 14px 16px; color: #29465e; font-weight: 600; background: #f8fafc; }
.layout .el-card__body { padding: 14px; }
.header-meta { font-size: 11px; color: #7e93a6; font-weight: 400; margin-left: 8px; }
.layout p { margin: 8px 0; font-size: 12px; line-height: 1.6; }
.slice-stage {
  --slice-limit: min(43vh, 440px);
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 120px;
  max-height: 60vh;
  padding: 0;
  background: #101923;
  border: 1px solid #263848;
  border-radius: 8px;
  overflow: hidden;
}
/* 图片盒与 SVG 共用相同比例与边界，不在点击区域内引入 contain 留白。 */
.slice { flex: 0 1 auto; position: relative; aspect-ratio: var(--slice-ratio); max-height: var(--slice-limit); }
.slice img { display: block; width: 100%; height: 100%; max-height: var(--slice-limit); object-fit: contain; }
.polygon-overlay { width: 100%; height: 100%; }
.slice-card .edit-controls { gap: 8px 10px; align-items: start; }
.slice-card .el-form-item { margin-bottom: 8px; min-width: 0; }
.slice-card .el-form-item__label { margin: 0; font-size: 12px; }
.slice-card .el-divider { margin: 20px 0; }
.slice-card .el-switch { max-width: 100%; height: auto; min-height: 32px; }
.slice-card .el-switch__label { white-space: normal; height: auto; line-height: 1.5; }
.slice-card .actions { gap: 8px; margin: 10px 0; }
.slice-card .actions .el-button { flex: 1; min-width: 0; }
.mesh-card .viewer-wrapper { margin-top: 10px; }
.mesh-card .mesh-viewer { height: clamp(220px, 43vh, 520px); min-height: 220px; }
.centerline-card .mesh-viewer { height: 240px; min-height: 200px; }
.mesh-card .toolbar { margin: 10px 0; gap: 12px; }
.mesh-card .actions { gap: 8px; margin: 10px 0; }
.mesh-card .actions .el-button { flex: 1 1 42%; white-space: normal; height: auto; min-height: 34px; padding: 8px; }
.mesh-tools .el-collapse-item__content { padding: 10px 0; }
.mesh-tools .el-textarea { margin: 10px 0; }
.status-footer { flex: 0 0 auto; display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: start; gap: 20px; padding: 0 14px; border: 1px solid #dce5ee; border-radius: 8px; background: #fff; }
.volume-summary { display: flex; flex-wrap: wrap; align-items: center; gap: 14px; min-height: 46px; font-size: 12px; }
.volume-summary strong { color: #326b96; font-size: 18px; font-variant-numeric: tabular-nums; }
.status-caption { color: #718498; }
.footer-logs { min-width: 0; border: 0; --el-collapse-header-height: 46px; }
.footer-logs .el-collapse-item__header { gap: 16px; font-size: 12px; }
.footer-logs .el-collapse-item__content { padding-bottom: 0; }
.latest-log { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; color: #718498; font-weight: 400; }
.footer-logs .logs { max-height: 120px; margin: 4px 0 10px; padding-left: 8px; }
.dark-mode .control-panel, .dark-mode .status-footer { background: #1a222c; border-color: #34495b; }
.dark-mode .column-title, .dark-mode .layout .el-card__header { background: #202e3b; color: #d4e2ee; border-color: #34495b; }
.dark-mode .console-collapse > .el-collapse-item > div > .el-collapse-item__header { background: #202e3b; }
.dark-mode .layout .el-card { border-color: #34495b; }
@media (min-width: 1700px) {
  .slice-stage { --slice-limit: min(48vh, 540px); }
  .mesh-card .mesh-viewer { height: min(48vh, 580px); }
}
@media (max-width: 1100px) {
  .layout { grid-template-columns: minmax(220px, 25fr) minmax(0, 35fr) minmax(0, 40fr); gap: 8px; }
  .app-container { padding: 10px; }
  .app-container h1 { font-size: 16px; }
  .layout .el-card__body { padding: 10px; }
  .console-collapse .el-collapse-item__content { padding: 12px; }
  .status-footer { gap: 12px; }
}
@media (max-width: 820px) {
  .app-container { height: auto; min-height: 100dvh; overflow: visible; }
  .layout { flex: none; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .layout > .control-panel { grid-column: 1 / -1; max-height: 340px; }
  .layout > section { overflow: visible; }
  .layout > .control-panel { overflow: auto; }
  .slice-stage { --slice-limit: 36vh; }
  .status-footer { grid-template-columns: 1fr; gap: 0; }
}
@media (max-width: 560px) {
  .layout {
    grid-template-columns: 1fr;
  }

  .app-container {
    padding: 12px;
  }
}
/* 医疗工作站：统一硬边框、紧凑网格和等高影像窗口。 */
:root { color-scheme: light; }
body { background: #ced7e0; }
#app { width: 100%; max-width: none; margin: 0; text-align: left; }
.app-container {
  --el-border-radius-base: 0px;
  --el-border-radius-small: 0px;
  --el-border-color: #aebdca;
  --el-color-primary: #24557b;
  padding: 6px;
  gap: 6px;
  background: #d6dee6;
}
.app-container > header { min-height: 42px; padding: 6px 12px; background: #193a57; color: #fff; }
.app-container h1 { color: #fff; font-size: 17px; }
.app-container > header .el-switch__label { color: #e4edf5; }
.layout { gap: 6px; grid-template-columns: 290px minmax(0, 1fr) minmax(0, 1fr); }
.layout > section { scrollbar-gutter: auto; }
.control-panel, .layout .el-card, .status-footer { border: 1px solid #aebdca; border-radius: 0; box-shadow: none; }
.layout .el-card { margin-bottom: 6px; }
.column-title, .layout .el-card__header { min-height: 36px; padding: 8px 10px; background: #e6edf3; border-bottom: 1px solid #aebdca; color: #193a57; }
.console-collapse { --el-collapse-header-height: 36px; }
.console-collapse > .el-collapse-item > div > .el-collapse-item__header { padding: 0 10px; background: #e6edf3; border-bottom: 1px solid #b7c4d0; }
.console-collapse .el-collapse-item__content { padding: 10px; }
.layout .el-card__body { padding: 10px; }
.layout .el-button, .layout .el-input__wrapper, .layout .el-select__wrapper,
.layout .el-radio-button__inner, .app-container .el-alert, .app-container .el-tag { border-radius: 0; }
.slice-stage { --slice-limit: clamp(240px, 42vh, 560px); height: var(--slice-limit); min-height: 240px; padding: 0; background: #0d1721; border: 1px solid #536779; }
.slice-card .slice { margin: auto; }
.mesh-card .mesh-viewer { height: clamp(240px, 42vh, 560px); min-height: 240px; border-radius: 0; border: 1px solid #536779; }
.mesh-card .viewer-wrapper { margin-top: 6px; }
.label-card { order: 2; }
.mesh-column { display: flex; flex-direction: column; }
.mesh-card { order: 0; flex: 0 0 auto; }
.centerline-card { order: 1; flex: 0 0 auto; }
.label-card { flex: 0 0 auto; }
.label-color { display: inline-block; width: 18px; height: 18px; border: 1px solid #66798a; vertical-align: middle; }
.label-card .el-checkbox { margin: 0; height: 24px; }
.tissue-previews { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
.tissue-preview { border: 1px solid #aebdca; min-width: 0; background: #e6edf3; }
.tissue-preview > div:first-child { padding: 6px; font-size: 12px; }
.tissue-preview .viewer-wrapper { margin: 0; }
.tissue-preview .mesh-viewer { height: 190px; min-height: 190px; border-radius: 0; }
.status-footer { padding: 0 10px; }
.dark-mode { background: #14212d; }
.dark-mode .tissue-preview { background: #202e3b; border-color: #536779; }
@media (max-width: 1100px) { .layout { grid-template-columns: 245px minmax(0, 1fr) minmax(0, 1fr); } }
@media (max-width: 820px) {
  .layout { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .layout > .control-panel { grid-column: 1 / -1; }
  .tissue-previews { grid-template-columns: 1fr; }
}
@media (max-width: 560px) { .layout { grid-template-columns: 1fr; } }
</style>
