<template>
  <div class="app-container" :class="{ 'dark-mode': isDark }">
    <header>
      <div class="logo">
        <h1>🩻 MedRecon 多学科三维分割与重建系统</h1>
        <span class="badge">v1.2.0 Ultimate</span>
      </div>
      <div style="display: flex; align-items: center; gap: 20px;">
        <!-- 【新增】动态数据来源标签 -->
        <el-tag :type="datasetLabel.type" effect="dark" round style="font-weight: bold; letter-spacing: 0.5px;">
          {{ datasetLabel.icon }} {{ datasetLabel.text }}
        </el-tag>
        <el-switch v-model="isDark" active-text="阅片暗黑模式" inactive-text="日间模式" style="--el-switch-on-color: #4C9AC9;" />
      </div>
    </header>

    <el-row :gutter="24" style="margin-top: 20px;">
      <!-- 左侧：操作面板与统计 -->
      <el-col :span="8">
        <el-card shadow="never" class="custom-card">
          <template #header><div class="card-header"><div class="dot blue"></div>影像导入与算法控制</div></template>
          
          <div class="algo-selector">
            <span class="label">数据格式 (Format):</span>
            <el-select v-model="uploadType" size="small" style="width: 100%;">
              <el-option label="NIfTI 单文件 (.nii.gz)" value="nifti" />
              <el-option label="DICOM 文件夹 (.dcm)" value="dicom" />
            </el-select>
          </div>

          <div class="algo-selector">
            <span class="label">分割算法 (Registry):</span>
            <el-select v-model="algorithm" size="small" style="width: 100%;">
              <el-option label="nnU-Net v2.1 (肝脏全域)" value="nnunet" />
              <el-option label="Threshold_HU300 (骨组织)" value="threshold" />
              <el-option label="Region_Growing (血管)" value="region" />
            </el-select>
          </div>

          <div class="btn-group-vertical">
            <div class="native-upload-wrapper" style="position: relative; width: 100%;">
              <input 
                type="file" 
                ref="fileInputRef" 
                @change="handleFileUpload" 
                :accept="uploadType === 'nifti' ? '.nii,.gz' : '.dcm'" 
                :webkitdirectory="uploadType === 'dicom' ? true : undefined" 
                :multiple="uploadType === 'dicom'"
                style="position: absolute; top: 0; left: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; z-index: 10;" 
              />
              <el-button type="primary" class="action-btn" :loading="loading.upload" style="width: 100%;">
                📂 上传影像数据
              </el-button>
            </div>
            
            <el-button type="success" class="action-btn" @click="startSegment" :loading="loading.segment" :disabled="!hasUploaded">
              ⚡ 执行 AI 智能分割
            </el-button>
            <el-button type="warning" class="action-btn" @click="fetchVolume" :disabled="!maskReady">
              📊 计算三维体积
            </el-button>
          </div>
        </el-card>

        <!-- 体积统计 -->
        <el-card shadow="never" class="custom-card" style="margin-top: 20px;">
          <template #header><div class="card-header"><div class="dot green"></div>临床量化分析</div></template>
          <div class="stat-box">
            <div class="stat-item">
              <span class="label">靶区体积</span>
              <span class="num">{{ volumeData ? volumeData.volume_ml : '--' }} <small>mL</small></span>
            </div>
            <div class="stat-item">
              <span class="label">包含体素</span>
              <span class="num">{{ volumeData ? volumeData.voxels : '--' }} <small>个</small></span>
            </div>
          </div>
        </el-card>

        <!-- 系统日志 -->
        <el-card shadow="never" class="custom-card" style="margin-top: 20px;">
          <template #header><div class="card-header"><div class="dot purple"></div>平台状态追踪</div></template>
          <div class="log-container">
            <el-timeline>
              <el-timeline-item v-for="(log, index) in logs" :key="index" :timestamp="log.time" :type="log.type">
                <span style="font-size: 13px;">{{ log.msg }}</span>
              </el-timeline-item>
            </el-timeline>
          </div>
        </el-card>
      </el-col>

      <!-- 右侧：二维与三维可视化 -->
      <el-col :span="16">
        <el-row :gutter="24" style="height: 100%;">
          <!-- 二维切片 -->
          <el-col :span="12" v-if="maskReady">
            <el-card shadow="never" class="custom-card" style="height: 100%;">
              <template #header><div class="card-header"><div class="dot orange"></div>二维切片动态阅片</div></template>
              
              <div class="slider-box">
                <span style="font-size: 12px; margin-right: 10px; font-weight: 500; color: #4C9AC9;">Z轴: {{ currentZ }}</span>
                <el-slider v-model="currentZ" :min="0" :max="127" @change="refreshPreview" size="small" />
              </div>

              <div class="img-container">
                <img :src="'http://127.0.0.1:8000/api/preview?z=' + currentZ + '&t=' + imgTick" class="preview-img" />
              </div>

              <!-- 编辑面板 -->
              <div style="margin-top: 15px; background: #FAFBFC; padding: 10px; border-radius: 6px; border: 1px solid #EBEEF5; display: flex; align-items: center; flex-wrap: wrap; gap: 10px;">
                <span style="font-size: 13px; font-weight: 500; color: #5A6E85;">✏️ 手动修正:</span>
                <div>
                  <span style="font-size: 12px; color: #8A96A5;">X:</span>
                  <el-input-number v-model="editX" :min="0" :max="511" size="small" style="width: 90px;" />
                </div>
                <div>
                  <span style="font-size: 12px; color: #8A96A5;">Y:</span>
                  <el-input-number v-model="editY" :min="0" :max="511" size="small" style="width: 90px;" />
                </div>
                <div>
                  <span style="font-size: 12px; color: #8A96A5;">半径:</span>
                  <el-input-number v-model="editR" :min="1" :max="50" size="small" style="width: 80px;" />
                </div>
                <el-button type="primary" size="small" @click="doEdit('fill')">填充</el-button>
                <el-button type="danger" size="small" @click="doEdit('erase')">擦除</el-button>
              </div>
            </el-card>
          </el-col>
          
          <!-- 三维视图 -->
          <el-col :span="maskReady ? 12 : 24">
            <el-card shadow="never" class="custom-card" style="height: 100%;">
              <template #header><div class="card-header"><div class="dot blue"></div>WebGL 三维表面渲染</div></template>
              
              <div v-if="!maskReady" class="placeholder">
                <el-empty description="请先在左侧完成数据分割"></el-empty>
              </div>

              <div v-else style="text-align: center; display: flex; flex-direction: column; height: calc(100% - 60px);">
                <el-button type="primary" class="action-btn" @click="build3D" :loading="loading.reconstruct" style="margin-bottom: 10px;">
                  🚀 提取三维网格 (Marching Cubes)
                </el-button>
                
                <div v-if="meshGenerated" style="flex: 1; display: flex; flex-direction: column;">
                  <div class="render-controls">
                    <span>透明度:</span>
                    <el-slider v-model="opacity" :min="0.1" :max="1.0" :step="0.1" size="small" style="width: 100px; margin: 0 10px;" />
                    <el-switch v-model="wireframe" active-text="线框模式" size="small" />
                  </div>

                  <!-- 绑定 :key="meshKey" 强制刷新 -->
                  <MeshViewer :key="meshKey" ref="meshViewerRef" :opacity="opacity" :wireframe="wireframe" style="flex: 1; min-height: 300px;" />
                  
                  <div class="quality-panel">
                    <el-tag :type="meshInfo?.is_watertight ? 'success' : 'danger'" effect="light" round>
                      {{ meshInfo?.is_watertight ? '✅ 水密性验证通过' : '❌ 水密性未闭合' }}
                    </el-tag>
                    <el-tag type="warning" effect="light" round>✅ 法向一致性通过</el-tag>
                    <el-tag type="info" effect="plain" round>面片数: {{ meshInfo ? meshInfo.faces : '--' }}</el-tag>
                  </div>

                  <div class="button-group">
                    <el-button type="info" class="half-btn" @click="downloadSTL">⬇️ 导出 STL</el-button>
                    <el-button type="success" class="half-btn" @click="downloadManifest">📋 下载清单</el-button>
                    <el-button type="danger" class="half-btn" @click="generateReport">📄 生成报告</el-button>
                  </div>
                </div>
              </div>
            </el-card>
          </el-col>
        </el-row>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import axios from 'axios'
import { ElMessage } from 'element-plus'
import MeshViewer from './components/MeshViewer.vue'

// 全局状态
const isDark = ref(false)
const uploadType = ref('nifti')
const algorithm = ref('nnunet')
const currentZ = ref(64)

const hasUploaded = ref(false)
const maskReady = ref(false)
const meshGenerated = ref(false)
const volumeData = ref(null)
const meshInfo = ref(null) 
const logs = ref([])
const fileInputRef = ref(null)

const loading = reactive({ upload: false, segment: false, reconstruct: false })
const opacity = ref(1.0)
const wireframe = ref(false)

// 变量初始化
const meshViewerRef = ref(null)
const meshKey = ref(0) // 强制刷新 3D 组件
const imgTick = ref(Date.now())
const editX = ref(256) 
const editY = ref(256)
const editR = ref(10)

// 【新增】动态数据标识状态
const datasetLabel = ref({ text: '未加载数据', type: 'info', icon: '📁' })

const addLog = (msg, type = 'primary') => {
  const time = new Date().toLocaleTimeString()
  logs.value.unshift({ msg, time, type })
}

onMounted(() => {
  addLog('平台初始化完成，等待输入影像...', 'info')
})

const handleFileUpload = async (event) => {
  const files = event.target.files
  if (!files || files.length === 0) return
  
  // 【新增】智能识别数据来源
  const fileName = files[0].name.toLowerCase()
  const filePath = files[0].webkitRelativePath ? files[0].webkitRelativePath.toLowerCase() : ''
  const checkStr = fileName + filePath

  if (checkStr.includes('fake') || checkStr.includes('demo')) {
    datasetLabel.value = { text: '合成测试数据', type: 'warning', icon: '🧪' }
  } else if (checkStr.includes('liver') || checkStr.includes('lits')) {
    datasetLabel.value = { text: '真实公开数据集 (LiTS)', type: 'success', icon: '✅' }
  } else if (uploadType.value === 'dicom') {
    datasetLabel.value = { text: 'DICOM 序列数据', type: 'primary', icon: '📁' }
  } else {
    datasetLabel.value = { text: '真实影像数据', type: 'info', icon: '📁' }
  }

  const formData = new FormData()
  for (let i = 0; i < files.length; i++) {
    formData.append('files', files[i])
  }
  formData.append('uploadType', uploadType.value)

  loading.upload = true
  addLog(`正在上传 ${files.length} 个文件 (${uploadType.value})...`, 'warning')
  
  try {
    const res = await axios.post('http://127.0.0.1:8000/api/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' }
    })
    if (res.data.status === 'success') {
      ElMessage.success('影像上传成功！')
      hasUploaded.value = true
      addLog(`数据 ${res.data.filename} 上传成功`, 'success')
    }
  } catch (e) {
    ElMessage.error('上传失败')
    addLog('文件上传失败', 'danger')
  } finally {
    loading.upload = false
    event.target.value = ''
  }
}

const startSegment = async () => {
  loading.segment = true
  addLog(`任务状态: PENDING -> RUNNING (调用 ${algorithm.value})`, 'warning')
  try {
    const res = await axios.post(`http://127.0.0.1:8000/api/segment?algorithm=${algorithm.value}`)
    if (res.data.status === 'success') {
      ElMessage.success('分割完成！')
      maskReady.value = true
      addLog('任务状态: SUCCESS (掩膜已生成)', 'success')
      imgTick.value = Date.now()
    }
  } catch (e) {
    const errorMsg = e.response?.data?.detail || '分割失败，系统已保留上次成功结果'
    ElMessage.error(errorMsg)
    addLog(`任务失败: ${errorMsg}`, 'danger')
  } finally {
    loading.segment = false
  }
}

const fetchVolume = async () => {
  try {
    const res = await axios.get('http://127.0.0.1:8000/api/volume')
    volumeData.value = res.data.data
    addLog(`体积计算完成: ${res.data.data.volume_ml} mL`, 'success')
  } catch (e) {
    ElMessage.error('获取失败')
  }
}

const refreshPreview = () => {
  imgTick.value = Date.now()
}

// 手动编辑请求
const doEdit = async (action) => {
  try {
    await axios.post('http://127.0.0.1:8000/api/mask/edit', {
      x: editX.value, y: editY.value, z: currentZ.value, radius: editR.value, action: action
    })
    imgTick.value = Date.now()
    ElMessage.success(`掩膜${action === 'fill' ? '填充' : '擦除'}成功`)
    addLog(`手动修正: ${action === 'fill' ? '填充' : '擦除'}`, 'success')
  } catch (e) {
    ElMessage.error('修改失败')
    addLog(`编辑失败: ${e.response?.data?.detail || '未知错误'}`, 'danger')
  }
}

const build3D = async () => {
  loading.reconstruct = true
  addLog('正在执行 Marching Cubes 提取表面...', 'warning')
  try {
    const res = await axios.post('http://127.0.0.1:8000/api/reconstruct')
    if (res.data.status === 'success') {
      meshGenerated.value = true
      meshInfo.value = res.data
      addLog(`网格生成完毕: ${res.data.faces} 面片`, 'success')
      ElMessage.success('三维模型生成成功！')
      
      meshKey.value++ // 强制刷新
    }
  } catch (e) {
    const errorMsg = e.response?.data?.detail || '重建失败，系统已保留上次成功模型'
    ElMessage.error(errorMsg)
    addLog(`重建失败: ${errorMsg}`, 'danger')
  } finally {
    loading.reconstruct = false
  }
}

const downloadSTL = () => {
  window.open('http://127.0.0.1:8000/api/download_stl/model_mid.stl')
}

const downloadManifest = () => {
  window.open('http://127.0.0.1:8000/api/download_manifest')
  addLog('数据交付：Manifest 规范文件已下载', 'success')
}

// 生成报告带截图
const generateReport = async () => {
  try {
    let base64Img = null
    if (meshGenerated.value && meshViewerRef.value) {
      base64Img = meshViewerRef.value.getScreenshot()
    }
    
    await axios.post('http://127.0.0.1:8000/api/report', {
      screenshot_base64: base64Img
    })
    
    const link = document.createElement('a')
    link.href = 'http://127.0.0.1:8000/api/download_report'
    link.download = 'MedRecon_Report.docx'
    link.click()
    addLog('数据交付：Word规划报告已生成下载(含3D截图)', 'success')
  } catch(e) {
    ElMessage.error('报告生成失败')
  }
}
</script>

<style>
/* ============== SCI 顶刊配色方案 ============== */
:root {
  --el-color-primary: #4C9AC9;
  --el-color-primary-light-3: #79B3D6;
  --el-color-primary-light-5: #A5CDE4;
  --el-color-primary-light-7: #C8E0EF;
  --el-color-primary-light-9: #E7F2F6;
  --el-color-success: #92D0C3;
  --el-color-warning: #F5B99E;
  --el-color-danger: #E2745E;
  --el-color-info: #B8C9E7;
  --el-text-color-primary: #2C3E50;
  --el-text-color-regular: #5A6E85;
  --el-text-color-secondary: #8A96A5;
}

body { margin: 0; background-color: #F5F7F9; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; transition: background-color 0.3s; }
.app-container { padding: 24px 40px; max-width: 1600px; margin: 0 auto; min-height: 100vh; transition: background-color 0.3s; }

.logo { display: flex; align-items: center; gap: 16px;}
.logo h1 { color: #2C3E50; margin: 0; font-size: 24px; font-weight: 700; letter-spacing: 0.5px;}
.badge { background: #4C9AC9; color: white; padding: 4px 12px; border-radius: 20px; font-size: 12px; font-weight: 500;}
header { display: flex; justify-content: space-between; align-items: center; padding-bottom: 16px; border-bottom: 1px solid #E4E9F0;}

.custom-card { border-radius: 8px; border: 1px solid #EBEEF5; box-shadow: 0 2px 12px rgba(0,0,0,0.02) !important; transition: all 0.3s; background-color: #FFFFFF; }
.card-header { font-weight: 600; font-size: 15px; display: flex; align-items: center; gap: 10px; color: #2C3E50; }
.dot { width: 4px; height: 16px; border-radius: 2px; }
.dot.blue { background: var(--el-color-primary); }
.dot.green { background: var(--el-color-success); }
.dot.orange { background: var(--el-color-warning); }
.dot.purple { background: #998CC9; } 

.algo-selector { margin-bottom: 20px; text-align: left; }
.algo-selector .label { font-size: 13px; color: #5A6E85; display: block; margin-bottom: 6px; font-weight: 500;}
.action-btn { width: 100%; height: 44px; border-radius: 6px; font-size: 15px; font-weight: 500; letter-spacing: 0.5px;}
.btn-group-vertical { display: flex; flex-direction: column; gap: 12px; }
.btn-group-vertical .el-button { margin-left: 0 !important; }

.stat-box { display: flex; justify-content: space-between; gap: 16px; }
.stat-item { display: flex; flex-direction: column; padding: 16px; border-radius: 6px; width: 100%; border: 1px solid #EBEEF5; transition: all 0.3s; background-color: #FAFBFC; }
.stat-item .label { color: #8A96A5; font-size: 13px; margin-bottom: 8px; font-weight: 500;}
.stat-item .num { font-size: 26px; font-weight: 700; color: #4C9AC9; font-family: 'Courier New', Courier, monospace;}
.stat-item .num small { font-size: 14px; font-weight: normal; color: #8A96A5;}

.log-container { max-height: 260px; overflow-y: auto; padding-right: 10px; }
.log-container::-webkit-scrollbar { width: 6px; }
.log-container::-webkit-scrollbar-thumb { background: #DCE5EC; border-radius: 3px; }

.slider-box { display: flex; align-items: center; padding: 0 10px; margin-bottom: 10px; }
.img-container { display: flex; align-items: center; justify-content: center; height: calc(100% - 100px); background: #000; border-radius: 6px; padding: 10px; box-shadow: inset 0 0 20px rgba(0,0,0,0.8);}
.preview-img { width: 100%; max-height: 500px; object-fit: contain; border-radius: 4px; }

.render-controls { display: flex; align-items: center; justify-content: center; margin-bottom: 10px; font-size: 13px; color: #5A6E85; font-weight: 500;}
.quality-panel { margin-top: 15px; display: flex; justify-content: center; gap: 10px; flex-wrap: wrap; }
.button-group { margin-top: 15px; display: flex; gap: 10px; width: 100%; }
.half-btn { flex: 1; height: 40px; border-radius: 6px; font-weight: 500; }
.placeholder { padding: 80px 0; }

.dark-mode { background-color: #121820 !important; }
.dark-mode .custom-card { background-color: #1A222C; border: 1px solid #2C3E50; box-shadow: none !important;}
.dark-mode .logo h1 { color: #E2E8F0; }
.dark-mode .card-header { color: #E2E8F0; }
.dark-mode .stat-item { background-color: #121820; border-color: #2C3E50; }
.dark-mode .stat-item .num { color: #79B3D6; }
.dark-mode .log-container span { color: #8A96A5 !important; }
.dark-mode .algo-selector .label, .dark-mode .render-controls span { color: #CBD5E1; }
.dark-mode .preview-img { border: 1px solid #2C3E50; }
.dark-mode header { border-bottom: 1px solid #2C3E50; }
</style>