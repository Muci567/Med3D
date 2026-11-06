<template>
  <div class="app-container" :class="{ 'dark-mode': isDark }">
    <header class="ribbon-shell">
      <div class="ribbon-title"><div class="logo"><h1>MedRecon</h1><span class="badge">医学影像三维重建工作台</span></div><span class="ribbon-case">{{ sourceSummary }}</span></div>
      <nav class="ribbon-bar" aria-label="工作流程">
        <button v-for="item in workflowItems" :key="item.id" class="ribbon-button" :class="{ selected: panelOpen && activePanel === item.id }" :aria-pressed="panelOpen && activePanel === item.id" :disabled="item.requiresMask && !segmentation" @click="openPanel(item.id)"><span class="step-number">{{ item.step }}</span><span>{{ item.label }}</span></button>
        <button class="ribbon-button layout-button" @click="focusedView = null; panelOpen = false"><span>▦</span><span>四视图</span></button>
      </nav>
      <div class="header-tools"><el-tag :type="currentCase?.provenance?.kind === 'synthetic' ? 'warning' : 'info'">{{ currentCase ? '病例已载入' : '等待导入' }}</el-tag><el-switch v-model="isDark" active-text="暗色模式" aria-label="阅片暗黑模式" /></div>
    </header>
    <div v-if="currentCase" class="case-bar">
      <span>{{ currentCase.display_name }}</span>
      <span>{{ selectedTarget ? organName(selectedTarget.name) : '尚未分割' }}</span>
      <span v-if="segmentation?.research_only" class="research-notice">实验候选 · 需人工确认</span>
      <span v-if="segmentation?.manually_edited">手动修正版本</span>
      <span v-if="pending.length">{{ pending.length }} 笔修正未保存</span>
    </div>
    <el-alert v-if="connectionError" :title="connectionError" type="error" show-icon :closable="false" />
    <el-alert v-if="staleCase" title="病例分割版本已变化，请刷新病例后再继续" description="旧模型已隐藏；未保存笔划尚未提交，刷新病例会清除这些笔划。" type="warning" show-icon :closable="false" />
    <div class="workspace-grid" :class="{ 'empty-workspace': !currentCase, 'inspector-hidden': !panelOpen }">
      <aside v-if="panelOpen">
        <div class="inspector-head"><strong>{{ workflowItems.find(item => item.id === activePanel)?.label || '任务状态' }}</strong><el-button text size="small" @click="panelOpen = false">收起</el-button></div>
        <div v-if="segmentation && activePanel !== 'project'" class="inspector-target">          <template v-if="segmentation"><label>当前观察、编辑和重建的标签</label><el-select v-model="selectedLabel" aria-label="目标标签" :disabled="busy || pending.length > 0" @change="changeTarget"><el-option v-for="target in targets" :key="target.label_id" :value="target.label_id" :label="`${organName(target.name)} · ${target.volume_ml.toFixed(2)} mL${target.voxel_count ? '' : '（空）'}`" /></el-select></template></div>
        <el-card v-if="activePanel === 'project'" shadow="never" class="custom-card">
          <template #header><div class="card-header">影像导入与病例</div></template>
          <label class="field-label">已有病例</label>
          <el-select :model-value="currentCase?.case_id" placeholder="选择已上传病例" @change="loadCase" :disabled="uploading || submitting || pending.length > 0">
            <el-option v-for="item in cases" :key="item.case_id" :value="item.case_id" :label="caseLabel(item)" />
          </el-select>
          <p v-if="currentCase" class="hint case-geometry">{{ currentCase.geometry.shape.join(' × ') }} 体素<br />体素间距 {{ currentCase.geometry.spacing.map(v => v.toFixed(2)).join(' × ') }} mm</p>
          <details class="settings-section" open>
          <summary>导入新影像</summary>
          <div class="form-row">
            <div><label>上传格式</label><el-select v-model="uploadType"><el-option label="NIfTI 文件" value="nifti" /><el-option label="DICOM 文件夹" value="dicom" /></el-select></div>
            <div><label>NIfTI 影像模态</label><el-select v-model="modality"><el-option label="CT（HU）" value="CT" /><el-option label="MR" value="MR" /></el-select></div>
          </div>
          <el-input v-if="uploadType === 'dicom'" v-model="seriesUid" placeholder="多序列时填写 Series UID" aria-label="DICOM Series UID" />
          <label>新影像来源登记</label>
          <el-select v-model="sourceKind" aria-label="影像来源类型"><el-option label="来源待核实" value="unverified" /><el-option label="公开数据（由上传者登记）" value="public" /><el-option label="合成测试数据（由上传者登记）" value="synthetic" /></el-select>
          <el-input v-if="sourceKind !== 'unverified'" v-model="sourceName" placeholder="数据集或测试数据名称" aria-label="来源名称" maxlength="160" />
          <el-input v-if="sourceKind === 'public'" v-model="sourceUrl" placeholder="公开来源链接 https://…" aria-label="来源链接" maxlength="1000" />
          <el-input v-if="sourceKind === 'public'" v-model="sourceLicense" placeholder="许可或使用条件（如已知）" aria-label="来源许可" maxlength="256" />
          <label class="upload-control">
            <input :key="uploadType" type="file" :accept="uploadType === 'nifti' ? '.nii,.nii.gz' : undefined" :webkitdirectory="uploadType === 'dicom' ? '' : undefined" :multiple="uploadType === 'dicom'" :disabled="uploading || submitting || pending.length > 0" @change="uploadCase" />
            <span>{{ uploading ? '正在上传并校验…' : '上传为新病例' }}</span>
          </label>
          <p class="hint">NIfTI 模态由你指定；DICOM 从影像标签读取。每次上传创建独立病例。</p>
          </details>
          <details v-if="currentCase?.provenance" class="settings-section">
          <summary>影像来源与推理记录</summary>
          <p v-if="currentCase?.provenance?.name" class="hint">来源登记：{{ currentCase.provenance.name }}。由上传者提供，未经系统独立核验。<a v-if="currentCase.provenance.url" :href="currentCase.provenance.url" target="_blank" rel="noopener noreferrer">查看来源</a></p>
          <p v-if="currentCase?.provenance?.inference_created_at" class="hint">本病例导入已有真实 AI 结果，原推理时间 {{ new Date(currentCase.provenance.inference_created_at).toLocaleString() }}；本次未重新推理。修正版本在历史中另存。</p>
          </details>
        </el-card>
        <el-card v-if="activePanel === 'ai'" shadow="never" class="custom-card">
          <template #header><div class="card-header">分割设置</div></template>
          <details class="settings-section" open>
          <summary>{{ segmentation ? '重新分割与算法设置' : '分割算法与参数' }}</summary>
          <label class="field-label">分割方法</label>
          <el-select v-model="method" :disabled="busy">
            <el-option label="肝脏 AI · TotalSegmentator / nnU-Net" value="liver-ai" :disabled="!capabilities.liver_ai_ready || currentCase?.geometry.modality === 'MR'" />
            <el-option label="多器官 AI · 器官 / 肺叶 / 血管 / 肌肉 / 骨" value="organs-ai" :disabled="!capabilities.organs_ai_ready || currentCase?.geometry.modality !== 'CT'" />
            <el-option label="强度阈值（半自动）" value="threshold" />
            <el-option label="区域增长（RAS 种子）" value="region-grow" />
          </el-select>
          <p v-if="isAi" class="hint">{{ method === 'organs-ai' ? 'TotalSegmentator 2.18.0，已注册器官，3 mm fast' : capabilities.liver_ai_message }}。仅支持 CT；使用真实预训练模型，不以阈值替代模型。</p>
          <el-select v-if="method === 'organs-ai'" v-model="aiTargets" multiple filterable aria-label="AI 分割部位" :disabled="busy"><el-option-group v-for="group in targetGroups" :key="group.category" :label="group.label"><el-option v-for="target in group.targets" :key="target.name" :value="target.name" :label="target.display_name || target.name" /></el-option-group></el-select>
          <p v-if="method === 'organs-ai'" class="hint">注册部位表示可调用范围，不代表每个组织都已通过独立精度验证；扫描未覆盖的组织可能为空。</p>
          <div v-if="!isAi" class="form-row">
            <div><label>阈值下限</label><el-input-number v-model="lower" :disabled="busy" controls-position="right" aria-label="阈值下限" /></div>
            <div><label>阈值上限</label><el-input-number v-model="upper" :disabled="busy" controls-position="right" aria-label="阈值上限" /></div>
          </div>
          <div v-if="method === 'region-grow'">
            <label>种子坐标（RAS mm，JSON 数组）</label><el-input v-model="seedsText" type="textarea" placeholder="[[12, 20, 35]]" :disabled="busy" aria-label="区域增长种子" />
            <label>排除种子（RAS mm，JSON 数组）</label><el-input v-model="excludeSeedsText" type="textarea" placeholder="[]" :disabled="busy" aria-label="区域增长排除种子" />
            <div class="form-row">
              <div><label>连通性</label><el-select v-model="connectivity" :disabled="busy" aria-label="区域增长连通性"><el-option :value="1" label="6 邻域" /><el-option :value="2" label="18 邻域" /><el-option :value="3" label="26 邻域" /></el-select></div>
              <div><label>最大体积（mm³，可选）</label><el-input-number v-model="maxVolumeMm3" :min="1" :max="1000000" :disabled="busy" controls-position="right" aria-label="区域增长最大体积" /></div>
            </div>
          </div>
          <div v-if="method !== 'organs-ai'" class="form-row"><el-checkbox v-model="fillHoles" :disabled="busy">填充内部孔洞</el-checkbox><el-checkbox v-model="largestOnly" :disabled="busy">仅保留最大连通域</el-checkbox></div>
          <p v-if="!isAi && keepComponents > 1" class="hint">沿用原参数：保留前 {{ keepComponents }} 个连通域。</p>
          <el-button type="success" class="action-btn" @click="startSegmentation" :disabled="!currentCase || busy || uploading || pending.length > 0" :loading="activeTask?.kind === 'segmentation' && busy">开始分割</el-button>
          </details>


        </el-card>
        <el-card v-if="activePanel === 'status'" shadow="never" class="custom-card">
          <template #header><div class="card-header">体积与任务状态</div></template>
          <div class="stat-box"><div><span>当前标签体积</span><strong>{{ selectedTarget ? selectedTarget.volume_ml.toFixed(2) : '—' }} <small>mL</small></strong></div><div><span>目标体素</span><strong>{{ selectedTarget?.voxel_count?.toLocaleString() ?? '—' }}</strong></div></div>
          <p v-if="activeTask" role="status">{{ taskName(activeTask) }}任务：<el-tag :type="activeTask.status === 'FAILED' ? 'danger' : activeTask.status === 'SUCCESS' ? 'success' : 'warning'">{{ activeTask.status }}</el-tag></p>
          <el-tag v-if="segmentation?.manually_edited" type="warning">手动修正版本</el-tag>
          <el-alert v-if="activeTask?.error" :title="taskErrorMessage(activeTask)" type="error" :closable="false" />
          <el-button v-if="surfaceError && qualityFailure" size="small" @click="loadSurfacePreview(activeTask, generation)">重试三维观察预览</el-button>
          <el-button v-if="currentCase" size="small" :disabled="submitting || loadingCase || (pending.length > 0 && !staleCase)" @click="loadCase(currentCase.case_id)">刷新病例状态</el-button>
          <details v-if="logs.length" class="settings-section"><summary>操作记录（{{ logs.length }}）</summary><div class="log-container"><p v-for="(log, index) in logs" :key="index"><time>{{ log.time }}</time> {{ log.message }}</p></div></details>
        </el-card>

        <el-card v-if="activePanel === 'view'" shadow="never" class="custom-card">
          <template #header><div class="card-header">阅片设置</div></template>
                      <div class="form-row window-controls"><div><label>窗位</label><el-input-number v-model="windowCenter" aria-label="窗位" /></div><div><label>窗宽</label><el-input-number v-model="windowWidth" :min="1" aria-label="窗宽" /></div></div>

          <el-checkbox v-model="showOverlay" :disabled="!segmentation">显示分割叠加</el-checkbox>
          <p class="hint">三个切片窗口共用窗宽、窗位和叠加设置。图像始终按物理比例完整显示。</p>
          <p class="hint">当前按源网格 X / Y / Z 切片。斜向扫描未经标准解剖面重采样。</p>
        </el-card>
        <el-card v-if="activePanel === 'edit'" shadow="never" class="custom-card">
          <template #header><div class="card-header">掩膜修正 · 源 Z 层</div></template>
          <p v-if="viewFlipped.axial" class="hint">Z 层已镜像，请先取消镜像再修正。</p>
                      <div v-if="segmentation" class="edit-toolbar">
              <el-select v-model="editTool" aria-label="修正工具" :disabled="busy"><el-option label="观察 / 滚动" value="inspect" /><el-option label="画笔补画" value="brush" /><el-option label="擦除目标" value="erase" /><el-option label="填充封闭区域" value="fill" /><el-option label="圈选补画" value="polygon-add" /><el-option label="圈选擦除" value="polygon-erase" /></el-select>
              <label v-if="['brush', 'erase'].includes(editTool)">半径（mm）<el-input-number v-model="editRadius" :min="0.5" :max="30" :step="0.5" :disabled="busy" aria-label="画笔半径" /></label>
              <el-button @click="undoStroke" :disabled="!pending.length || busy">撤销笔划</el-button><el-button @click="redoStroke" :disabled="!redo.length || busy">重做</el-button>
              <el-button @click="discardStrokes" :disabled="!pending.length || submitting || loadingCase">丢弃笔划</el-button>
              <el-checkbox v-model="autoRebuild" :disabled="busy">保存后重建三维</el-checkbox>
              <el-button @click="validateEdits(false)" :disabled="!pending.length || busy">检查修正</el-button>
              <el-button type="primary" @click="saveEdits" :disabled="!pending.length || busy">保存修正（{{ pending.length }}）</el-button>
            </div>
            <el-alert v-if="segmentation?.research_only" title="实验肿瘤候选，需人工确认" description="该结果尚未通过稳定精度验证。编辑、重建和导出不会改变其研究状态；空结果不代表没有肿瘤。" type="warning" show-icon :closable="false" />
            <p v-if="editTool.startsWith('polygon-')" class="hint">按住鼠标沿边界圈选，松开后自动闭合；至少经过三个不同体素。轮廓不可交叉，圈选不使用画笔半径。</p>
            <el-alert v-if="editValidation" :title="editValidation.message" :type="editValidation.valid ? 'success' : 'error'" :closable="false" show-icon />
            <ol v-if="pending.length" class="draft-list" aria-label="未保存修正列表"><li v-for="(stroke, index) in pending" :key="index" :class="{ 'error-text': editValidation?.operationIndex === index }">{{ strokeName(stroke.operation) }}<span v-if="editValidation?.counts"> · 改变 {{ editValidation.counts[index] }} 体素</span> <el-button size="small" :disabled="busy" @click="removeStroke(index)" :aria-label="`删除第 ${index + 1} 笔修正`">删除此笔</el-button></li></ol>

                    <details v-if="segmentation" class="settings-section"><summary>连通域筛选（高级）</summary><label>保留当前标签前 N 个连通域</label><el-input-number v-model="componentKeep" :min="1" :max="255" :disabled="busy" aria-label="保留连通域数量" /><label>最小体积（mm³）</label><el-input-number v-model="componentMin" :min="0" :disabled="busy" aria-label="连通域最小体积" /><el-button class="action-btn" @click="queueComponents" :disabled="busy || pending.length > 0">加入修正草稿</el-button><p class="hint">按 26 邻域与体积筛选当前标签，保护其他标签；会删除未保留的小结构，骨组织请谨慎。先检查改变体素数，再保存为新版本，可恢复。</p></details>
                      <details v-if="segmentation" class="settings-section"><summary>修正操作说明</summary><p class="hint">修正仅作用于当前 Z 层，默认保护其他标签。彩色轮廓是未保存示意；保存前自动检查整批修正，成功后更新掩膜和体积，旧模型与报告失效。填充需点击封闭背景。检查或保存失败时保留草稿，可删除错误笔划后重试。</p></details>
            <div v-if="versions.length" class="history-controls"><el-select v-model="restoreId" aria-label="掩膜历史版本" :disabled="busy || pending.length > 0"><el-option v-for="version in versions" :key="version.task_id" :value="version.task_id" :label="`${version.task_id === currentCase.segmentation_task_id ? '当前 · ' : ''}${version.method} · ${version.task_id.slice(0, 8)}`" /></el-select><el-button @click="restoreVersion" :disabled="!restoreId || restoreId === currentCase.segmentation_task_id || busy || pending.length > 0">恢复为新版本</el-button></div>
            <details v-if="versions.length" class="version-tree"><summary>查看掩膜版本树（{{ versions.length }}）</summary><el-tree :data="versionTree" node-key="id" default-expand-all :props="{ label: 'label', children: 'children' }" /><p class="hint">恢复会另存为新版本。历史成果保留，避免误删仍被模型或报告引用的版本。</p></details>

        </el-card>
        <el-card v-if="activePanel === 'model'" shadow="never" class="custom-card">
          <template #header><div class="card-header">三维重建与显示</div></template>
                    <details class="settings-section">
          <summary>重建参数 · {{ smoothing === 0 ? '保留原始表面' : `平滑 ${smoothing} 次` }}</summary>
          <label>Taubin 平滑迭代次数（0 关闭）</label>
          <el-input-number v-model="smoothing" :min="0" :max="100" :disabled="busy" aria-label="平滑迭代次数" />
          <p class="hint">平滑仅调整重建表面，不会提高分割精度。导出保留源影像 RAS/mm 坐标。</p>
          </details>
          <el-button type="primary" class="action-btn" @click="startReconstruction" :disabled="!selectedTarget?.voxel_count || busy || uploading || pending.length > 0" :loading="activeTask?.kind === 'reconstruction' && busy">生成三维模型</el-button>
          <p class="hint">生成三档 STL 模型及 Word 报告。</p>

          <template v-if="reconstruction || surface || tissues || centerline">            <template v-if="tissues"><label>显示内容</label><el-select v-model="tissueChoice" aria-label="分离组织预览" placeholder="当前标签模型 / 中心线" :empty-values="[null, undefined]" :disabled="busy"><el-option label="当前标签模型 / 中心线" value="" /><el-option v-for="t in tissues.manifest.tissues" :key="t.label_id" :value="t.label_id" :label="`${organName(t.name)} · ${(t.volume_mm3 / 1000).toFixed(2)} mL`" /></el-select></template>
            <div class="render-controls">
              <el-select v-if="reconstruction && !chosenTissue" v-model="lod" aria-label="模型细节等级"><el-option v-for="(_, level) in manifest.lods" :key="level" :value="level" :label="level.toUpperCase()" /></el-select>
              <el-tag v-else-if="chosenTissue" type="info">独立组织 · MID · 已通过所列检查</el-tag>
              <el-tag v-else-if="surface" type="warning">仅供观察 · 未通过质检</el-tag>
              <el-tag v-else type="info">中心线图 · RAS / mm</el-tag>
              <span>透明度</span><el-slider v-model="opacity" :min="0.1" :max="1" :step="0.1" aria-label="模型透明度" /><el-switch v-model="wireframe" active-text="线框" aria-label="线框" />
              <el-checkbox v-if="centerline" v-model="showCenterline">中心线叠加</el-checkbox>
            </div>
</template>
                    <details class="settings-section">
          <summary>多组织分离与中心线</summary>
          <label>待分离组织</label>
          <el-select v-if="segmentation" v-model="tissueLabels" multiple aria-label="待分离组织" :disabled="busy || pending.length > 0"><el-option v-for="target in targets.filter(t => t.voxel_count)" :key="target.label_id" :value="target.label_id" :label="organName(target.name)" /></el-select>
          <el-button class="action-btn" @click="startAnalysis('tissues')" :disabled="!tissueLabels.length || busy || pending.length > 0">分离已有组织并重建</el-button>
          <el-button class="action-btn" @click="startAnalysis('centerline')" :disabled="!selectedTarget?.voxel_count || busy || pending.length > 0">提取当前标签中心线</el-button>
          <p class="hint">组织分离使用当前已有标签，不自动识别新器官。中心线为三维体素骨架，适用于管状结构观察，不作为临床测量。</p>
          </details>

        </el-card>
        <el-card v-if="activePanel === 'export'" shadow="never" class="custom-card">
          <template #header><div class="card-header">成果与导出</div></template>
                      <div v-if="segmentation" class="download-row"><a :href="segmentation.downloads['mask.nii.gz']" download>下载掩膜</a><a :href="segmentation.downloads['run.json']" download>分割记录</a><a :href="segmentation.downloads['label.json']" download>标签字典</a></div>
          <template v-if="reconstruction || surface || tissues || centerline">            <details v-if="tissues || centerline" class="settings-section"><summary>组织与中心线分析成果</summary><p v-if="centerline" class="hint">{{ centerline.analysis.voxel_count.toLocaleString() }} 个骨架点 · 图总长 {{ centerline.analysis.total_graph_length_mm.toFixed(2) }} mm（所有分支之和，不是单根血管长度）。半径为距离估计；各向异性与分叉簇会影响结果。</p><div class="download-row"><a v-if="centerline" :href="centerline.downloads['centerline.json']" download>中心线与分支记录</a><a v-if="tissues" :href="tissues.downloads['tissues.json']" download>组织分离清单</a><template v-if="chosenTissue"><a :href="tissues.downloads[chosenTissue.mask]" download>组织掩膜</a><a :href="tissues.downloads[chosenTissue.model]" download>组织 STL</a><a :href="tissues.downloads[chosenTissue.manifest]" download>组织质检清单</a></template></div></details>
            <p v-if="surface" class="hint">{{ surface.coordinate_system }} / {{ surface.unit }} · {{ surface.n_faces.toLocaleString() }} 面。保留所有分割结构，未删除碎片或修改原始掩膜。全局自相交未检查，正式导出受质检约束。</p>
            <template v-if="reconstruction && !chosenTissue">
            <el-alert v-if="manifest.mask_unchanged" title="当前为编辑后的三维表面，分割掩膜未改变" type="warning" :closable="false" />
            <div class="quality-panel">
              <el-tag :type="lodQuality?.details.is_watertight ? 'success' : 'danger'">水密性：{{ lodQuality?.details.is_watertight ? '通过' : '未通过' }}</el-tag>
              <el-tag :type="lodQuality?.details.is_winding_consistent ? 'success' : 'danger'">面片绕序：{{ lodQuality?.details.is_winding_consistent ? '一致' : '不一致' }}</el-tag>
              <el-tag type="info">{{ manifest.coordinate_system }} / {{ manifest.unit }} · {{ manifest.lods[lod].n_faces.toLocaleString() }} 面</el-tag>
            </div>
            <p class="hint quality-limit">{{ lodQuality?.unchecked?.includes('self_intersection') ? '自相交未检查 · ' : '' }}尚未验证打印用途。</p>
            <el-alert v-if="manifest.lods[lod].errors && !manifest.lods[lod].errors.volume_within_budget" title="当前档网格体积误差超过 2% 预算，仅供预览并需人工检查" type="warning" show-icon :closable="false" />
            <details class="settings-section"><summary>质量检查范围与重建误差</summary>
            <p class="hint">质检范围：{{ lodQuality?.scope === 'surface_with_vertex_links' ? '边与顶点流形、封闭性和绕序' : '历史版本的基础表面检查，以该清单为准' }}。未检查：{{ lodQuality?.unchecked?.map(item => ({ self_intersection: '全局自相交', vertex_manifold: '顶点流形' }[item] || item)).join('、') }}。尚未验证打印用途。</p>
            <p v-if="manifest.lods[lod].errors" class="hint">当前档网格相对体积误差 {{ (manifest.lods[lod].errors.relative_volume_error * 100).toFixed(2) }}%；{{ manifest.lods[lod].errors.volume_within_budget ? '在 2% 预算内' : '超过 2% 预算，仅供预览并需人工检查' }}。表面距离为采样顶点近似，不能视为严格 Hausdorff 验收。</p>
            <p class="hint">High 网格体积 {{ (manifest.volume_mm3 / 1000).toFixed(2) }} mL；分割体素体积 {{ selectedTarget.volume_ml.toFixed(2) }} mL。表面插值与平滑可能产生差异。</p>
            </details>
            <div class="download-row"><a :href="meshUrl" download>下载 {{ lod.toUpperCase() }} STL</a><a :href="reconstruction.downloads['model_manifest.json']" download>模型清单</a><a :href="reconstruction.downloads[manifest.report_file]" download>Word 报告</a></div>
            <el-button class="capture-report" @click="downloadScreenshotReport" :loading="reporting" :disabled="busy || pending.length > 0">下载含当前三维截图的报告</el-button>
            <details class="mesh-edit-controls settings-section"><summary>局部模型编辑（高级）</summary><p class="hint">使用当前模型拓扑索引。仅修改三维表面，不改变影像和掩膜；编辑后重新质检，失败时保留原模型。合并精度按坐标小数位取整近似，不代表欧氏距离焊接。</p><div class="download-row"><a :href="`/api/tasks/${currentCase.reconstruction_task_id}/topology`" target="_blank" rel="noopener">查看顶点与面索引</a></div><label>顶点索引（JSON 数组）</label><el-input v-model="meshVertices" aria-label="模型编辑顶点索引" placeholder="[0,1,2]" :disabled="busy" /><label>位移（RAS mm，JSON 数组）</label><el-input v-model="meshTranslation" aria-label="模型编辑位移" placeholder="[0,0,0]" :disabled="busy" /><label>删除的面索引（JSON 数组，可选）</label><el-input v-model="meshFaces" aria-label="模型编辑面索引" placeholder="[]" :disabled="busy" /><el-button @click="startMeshEdit" :disabled="busy || pending.length > 0">编辑模型并另存新版本</el-button></details>
            </template></template>
          <p v-if="!segmentation" class="hint">完成分割后可查看与下载成果。</p>
        </el-card>
      </aside>
      <main class="viewport-main">
        <div class="view-grid" :class="{ 'has-focus': focusedView }">
          <ViewPane v-show="!focusedView || focusedView === 'axial'" title="Z 向切片" mirror :flipped="viewFlipped.axial" :expanded="focusedView === 'axial'" @expand="toggleViewFocus('axial')" @flip="toggleViewFlip('axial')">
            <div class="slice-view-body" :class="{ 'flip-content': viewFlipped.axial }">
              <SliceEditor v-if="previewImageUrl" :key="currentCase.case_id" :src="previewImageUrl" :geometry="currentCase.geometry" :z="currentZ" :label-id="selectedLabel" :tool="panelOpen && activePanel === 'edit' ? editTool : 'inspect'" :radius="editRadius" :pending="pending" :disabled="!segmentation || busy || !showOverlay || previewLoading || previewFailed || viewFlipped.axial" @stroke="queueStroke" @invalid-stroke="message => ElMessage.warning(message)" @error="previewFailed = true; previewLoading = false" @load="previewFailed = false; previewLoading = false" />
            </div>
            <div v-if="!previewImageUrl || previewFailed" class="viewport-message" role="status">{{ previewFailed ? '切片加载失败，请刷新病例' : previewLoading ? '正在加载切片…' : currentCase ? '等待影像' : '从顶部导入影像或选择病例' }}</div>
            <template #footer><span>Z {{ currentZ + 1 }} / {{ maxZ + 1 }}</span><el-slider v-model="currentZ" :min="0" :max="maxZ" :disabled="!currentCase || pending.length > 0 || busy" aria-label="Z 层切片" /><span v-if="pending.length" class="view-warning">{{ pending.length }} 笔未保存</span></template>
          </ViewPane>
          <ViewPane v-show="!focusedView || focusedView === 'coronal'" title="Y 向切片" mirror :flipped="viewFlipped.coronal" :expanded="focusedView === 'coronal'" @expand="toggleViewFocus('coronal')" @flip="toggleViewFlip('coronal')">
            <SlicePreview :src="coronalPreviewUrl" title="源 Y 层切片" :flipped="viewFlipped.coronal" @stale="markCaseStale" />
            <template #footer><span>Y {{ currentY + 1 }} / {{ currentCase?.geometry.shape[1] || 1 }}</span><el-slider v-model="currentY" :min="0" :max="Math.max((currentCase?.geometry.shape[1] || 1) - 1, 0)" :disabled="!currentCase || busy" aria-label="冠状面 Y 层" /></template>
          </ViewPane>
          <ViewPane v-show="!focusedView || focusedView === 'sagittal'" title="X 向切片" mirror :flipped="viewFlipped.sagittal" :expanded="focusedView === 'sagittal'" @expand="toggleViewFocus('sagittal')" @flip="toggleViewFlip('sagittal')">
            <SlicePreview :src="sagittalPreviewUrl" title="源 X 层切片" :flipped="viewFlipped.sagittal" @stale="markCaseStale" />
            <template #footer><span>X {{ currentX + 1 }} / {{ currentCase?.geometry.shape[0] || 1 }}</span><el-slider v-model="currentX" :min="0" :max="Math.max((currentCase?.geometry.shape[0] || 1) - 1, 0)" :disabled="!currentCase || busy" aria-label="矢状面 X 层" /></template>
          </ViewPane>
          <ViewPane v-show="!focusedView || focusedView === 'model'" title="三维模型" :expanded="focusedView === 'model'" @expand="toggleViewFocus('model')" @reset="meshViewer?.resetView()">
            <MeshViewer v-if="reconstruction || surface || tissues || centerline" ref="meshViewer" :src="displayMeshUrl" :surface="chosenTissue ? null : surface" :centerline="displayCenterline" :opacity="opacity" :wireframe="wireframe" />
            <div v-else class="viewport-message" role="status">{{ surfaceError || (staleCase ? '病例版本已变化，请刷新病例' : surfaceLoading ? '正在加载三维预览…' : busy ? '正在处理…' : qualityFailure ? '未通过表面质检，请查看任务状态' : segmentation ? '从顶部「三维重建」生成模型' : '完成分割后可生成三维模型') }}</div>
            <template #footer><span v-if="surface" class="view-warning">仅供观察 · 未通过质检</span><span v-else>拖动旋转 · 滚轮缩放 · 右键平移</span></template>
          </ViewPane>
        </div>
      </main>
    </div>
  </div>
</template>

<script setup>
import { ref, shallowRef, reactive, computed, watch, onMounted, onBeforeUnmount, defineAsyncComponent } from 'vue'
import { ElMessage } from 'element-plus'
const MeshViewer = defineAsyncComponent(() => import('./components/MeshViewer.vue'))
import { api, errorMessage } from './api/client'
import SliceEditor from './components/SliceEditor.vue'
import ViewPane from './components/ViewPane.vue'
import SlicePreview from './components/SlicePreview.vue'

const isDark = ref(false), cases = ref([]), currentCase = ref(null)
const capabilities = ref({ liver_ai_ready: false }), connectionError = ref('')
const uploadType = ref('nifti'), modality = ref('CT'), seriesUid = ref(''), uploading = ref(false)
const sourceKind = ref('unverified'), sourceName = ref(''), sourceUrl = ref(''), sourceLicense = ref('')
const aiTargets = ref(['kidney_left', 'kidney_right']), selectedLabel = ref(1)
const method = ref('threshold'), lower = ref(300), upper = ref(3000), seedsText = ref('[]'), excludeSeedsText = ref('[]'), connectivity = ref(1), maxVolumeMm3 = ref(null)
const fillHoles = ref(false), keepComponents = ref(null), smoothing = ref(0), originalParameters = ref({})
const largestOnly = computed({ get: () => keepComponents.value === 1, set: value => { keepComponents.value = value ? 1 : null } })
const segmentation = ref(null), reconstruction = ref(null), activeTask = ref(null), submitting = ref(false), loadingCase = ref(false)
const surface = shallowRef(null), surfaceLoading = ref(false), surfaceError = ref('')
const currentX = ref(0), currentY = ref(0), currentZ = ref(0), showOverlay = ref(true), windowCenter = ref(40), windowWidth = ref(400), previewFailed = ref(false)
const previewImageUrl = ref(''), previewLoading = ref(false), staleCase = ref(false)
const opacity = ref(1), wireframe = ref(false), lod = ref('mid'), logs = ref([])
const pending = ref([]), redo = ref([]), editTool = ref('inspect'), editRadius = ref(3), autoRebuild = ref(true)
const editValidation = ref(null)
const versions = ref([]), restoreId = ref(''), meshViewer = ref(null), reporting = ref(false)
const tissues = shallowRef(null), centerline = shallowRef(null), tissueChoice = ref(''), showCenterline = ref(true)
const tissueLabels = ref([]), componentKeep = ref(1), componentMin = ref(0)
const meshVertices = ref('[]'), meshTranslation = ref('[0,0,0]'), meshFaces = ref('[]')
const panelOpen = ref(false), activePanel = ref('project')
const workflowItems = [
  { id: 'project', step: '1', label: '影像与病例' },
  { id: 'view', step: '2', label: '阅片设置' },
  { id: 'ai', step: '3', label: '分割设置' },
  { id: 'edit', step: '4', label: '掩膜修正', requiresMask: true },
  { id: 'model', step: '5', label: '三维重建' },
  { id: 'export', step: '6', label: '成果导出' },
  { id: 'status', step: '•', label: '任务状态' },
]
const focusedView = ref(null)
const viewFlipped = reactive({ axial: false, coronal: false, sagittal: false, model: false })
const versionTree = computed(() => {
  const nodes = new Map(versions.value.map(v => [v.task_id, { id: v.task_id, label: `${v.task_id === currentCase.value?.segmentation_task_id ? '当前 · ' : ''}${v.method} · ${v.task_id.slice(0, 8)}`, children: [] }]))
  const roots = []
  for (const v of [...versions.value].reverse()) {
    const parent = nodes.get(v.source_task_id)
    if (parent && v.source_task_id !== v.task_id) parent.children.push(nodes.get(v.task_id))
    else roots.push(nodes.get(v.task_id))
  }
  return roots
})
const chosenTissue = computed(() => tissues.value?.manifest.tissues.find(t => t.label_id === tissueChoice.value))
const displayMeshUrl = computed(() => chosenTissue.value ? tissues.value.downloads[chosenTissue.value.model] : meshUrl.value || '')
const displayCenterline = computed(() => showCenterline.value && centerline.value?.analysis.label_id === (chosenTissue.value?.label_id || selectedLabel.value) ? centerline.value.analysis : null)
let rebuildAfterEdit = null
let timer, generation = 0, mounted = true
const busy = computed(() => staleCase.value || submitting.value || loadingCase.value || ['PENDING', 'RUNNING'].includes(activeTask.value?.status))
const editContext = computed(() => [currentCase.value?.case_id, currentCase.value?.segmentation_task_id, selectedLabel.value, currentZ.value].join(':'))
const isAi = computed(() => ['liver-ai', 'organs-ai'].includes(method.value))
const targets = computed(() => segmentation.value?.targets || (segmentation.value ? [segmentation.value.target] : []))
const selectedTarget = computed(() => targets.value.find(target => target.label_id === selectedLabel.value))
const organName = name => targets.value.find(target => target.name === name)?.display_name || capabilities.value.ai_targets?.find(target => target.name === name)?.display_name || (name === 'target' ? '目标区域' : name)
const targetGroups = computed(() => {
  const labels = { organ: '器官', lung: '肺叶', airway: '气道', vessel: '血管', muscle: '肌肉', bone: '骨骼' }
  return Object.entries(labels).map(([category, label]) => ({ category, label, targets: (capabilities.value.ai_targets || []).filter(target => target.category === category) })).filter(group => group.targets.length)
})
const strokeName = operation => operation.op === 'polygon' ? (operation.mode === 'erase' ? '圈选擦除' : '圈选补画') : ({ brush: '画笔补画', erase: '擦除目标', fill: '填充封闭区域', components: '当前标签连通域筛选（整个三维掩膜）' }[operation.op] || operation.op)
const sourceSummary = computed(() => !currentCase.value ? '尚未载入影像' : ({ public: '公开来源 · 上传者登记', synthetic: '合成测试 · 上传者登记' }[currentCase.value.provenance?.kind] || '影像来源待核实'))
const taskName = task => ({ segmentation: '分割', reconstruction: '重建', 'mask-edit': '修正', 'mesh-edit': '模型编辑', centerline: '中心线', tissues: '组织分离' }[task.kind] || task.kind)
const maxZ = computed(() => Math.max((currentCase.value?.geometry.shape[2] || 1) - 1, 0))
const manifest = computed(() => reconstruction.value?.manifest)
const lodQuality = computed(() => manifest.value?.lods[lod.value]?.quality_check)
const meshUrl = computed(() => reconstruction.value?.downloads[manifest.value?.lods[lod.value]?.file])
const isQualityFailure = (task) => task?.kind === 'reconstruction' && task.status === 'FAILED' && (task.error?.code === 'MESH_QUALITY_FAILED' || (task.error?.code === 'INVALID_INPUT' && task.error?.message?.startsWith('Mesh quality check failed:')))
const taskErrorMessage = (task) => {
  if (!isQualityFailure(task)) return task.error.message
  const detail = task.error?.message?.replace(/^Mesh quality check failed:\s*/i, '').trim()
  return `三维表面未通过质量检查：${detail || '存在异常连接或其他表面缺陷'}。可查看观察预览，正式导出暂不可用。`
}
const qualityFailure = computed(() => isQualityFailure(activeTask.value) && activeTask.value.source_task_id === currentCase.value?.segmentation_task_id && (activeTask.value.target_label_id || segmentation.value?.target.label_id) === selectedLabel.value)
const previewUrl = computed(() => currentCase.value && !loadingCase.value && !staleCase.value ? `/cases/${currentCase.value.case_id}/preview?z=${currentZ.value}&overlay=${showOverlay.value}&window_center=${windowCenter.value ?? 40}&window_width=${windowWidth.value ?? 400}&run=${currentCase.value.segmentation_task_id || ''}${segmentation.value ? `&label_id=${selectedLabel.value}` : ''}` : '')
const mprUrl = (plane, index) => currentCase.value && !loadingCase.value && !staleCase.value ? `/api/cases/${currentCase.value.case_id}/mpr?plane=${plane}&index=${index}&overlay=${showOverlay.value}&window_center=${windowCenter.value ?? 40}&window_width=${windowWidth.value ?? 400}&run=${currentCase.value.segmentation_task_id || ''}${segmentation.value ? `&label_id=${selectedLabel.value}` : ''}` : ''
const coronalPreviewUrl = computed(() => mprUrl('coronal', currentY.value))
const sagittalPreviewUrl = computed(() => mprUrl('sagittal', currentX.value))
const addLog = (message) => { logs.value.unshift({ message, time: new Date().toLocaleTimeString() }); logs.value = logs.value.slice(0, 20) }
const caseLabel = (item) => `${item.display_name} · ${item.case_id.slice(0, 8)}`
const fail = (error) => { const message = errorMessage(error); ElMessage.error(message); addLog(message) }

function openPanel(panel) {
  activePanel.value = panel
  panelOpen.value = true
}

function toggleViewFocus(view) {
  focusedView.value = focusedView.value === view ? null : view
}

function toggleViewFlip(view) { viewFlipped[view] = !viewFlipped[view] }

async function refreshCases() { cases.value = (await api.get('/cases')).data.cases }

function clearSurface() { surface.value = null; surfaceError.value = ''; surfaceLoading.value = false }

function markCaseStale() {
  staleCase.value = true
  reconstruction.value = null
  tissues.value = null; centerline.value = null; tissueChoice.value = ''
  clearSurface()
  rebuildAfterEdit = null
}

watch(previewUrl, async (url, _, cleanup) => {
  const controller = new AbortController()
  let objectUrl
  cleanup(() => { controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl) })
  previewImageUrl.value = ''
  previewLoading.value = Boolean(url)
  previewFailed.value = false
  if (!url) return
  try {
    const response = await api.get(url, { responseType: 'blob', signal: controller.signal })
    if (controller.signal.aborted || url !== previewUrl.value) return
    objectUrl = URL.createObjectURL(response.data)
    previewImageUrl.value = objectUrl
  } catch (error) {
    if (controller.signal.aborted || url !== previewUrl.value) return
    if (error.response?.status === 409) markCaseStale()
    else previewFailed.value = true
    previewLoading.value = false
  }
})

async function checkCaseVersion() {
  if (!currentCase.value || loadingCase.value || submitting.value || ['PENDING', 'RUNNING'].includes(activeTask.value?.status)) return
  const caseId = currentCase.value.case_id, token = generation
  try {
    const item = (await api.get(`/cases/${caseId}`)).data
    if (token === generation && !loadingCase.value && !submitting.value && !['PENDING', 'RUNNING'].includes(activeTask.value?.status) && item.segmentation_task_id !== currentCase.value.segmentation_task_id) markCaseStale()
  } catch { /* Slice loads and writes still check their source version. */ }
}

function restoreParameters(parameters) {
  originalParameters.value = parameters || {}
  method.value = parameters?.method || segmentation.value?.original_method || 'threshold'
  if (!['liver-ai', 'organs-ai', 'threshold', 'region-grow'].includes(method.value)) method.value = 'threshold'
  aiTargets.value = [...(parameters?.ai_targets || segmentation.value?.model?.requested_targets || ['kidney_left', 'kidney_right'])]
  lower.value = parameters?.lower ?? 300
  upper.value = parameters?.upper ?? 3000
  fillHoles.value = parameters?.fill_holes ?? false
  keepComponents.value = parameters?.keep_components ?? null
  seedsText.value = JSON.stringify(parameters?.seeds_ras_mm || [])
  excludeSeedsText.value = JSON.stringify(parameters?.exclude_seeds_ras_mm || [])
  connectivity.value = parameters?.connectivity ?? 1
  maxVolumeMm3.value = parameters?.max_volume_mm3 ?? null
  if (currentCase.value.geometry.modality !== 'CT' && isAi.value) method.value = 'threshold'
}

async function loadSurfacePreview(task, token) {
  if (!qualityFailure.value || task.source_task_id !== currentCase.value?.segmentation_task_id) return
  const label = selectedLabel.value
  surfaceLoading.value = true
  surfaceError.value = ''
  try {
    const result = (await api.get(`/tasks/${task.task_id}/surface-preview`)).data
    if (!mounted || token !== generation || selectedLabel.value !== label || activeTask.value?.task_id !== task.task_id) return
    if (result.preview_only !== true || result.export_allowed !== false || result.task_id !== task.task_id || result.source_task_id !== currentCase.value?.segmentation_task_id || result.case_id !== currentCase.value?.case_id) throw new Error('观察预览与当前分割不一致，请刷新病例。')
    surface.value = result
  } catch (error) {
    if (mounted && token === generation && selectedLabel.value === label && activeTask.value?.task_id === task.task_id) surfaceError.value = `三维观察预览加载失败：${errorMessage(error)}`
  } finally { if (token === generation && selectedLabel.value === label && activeTask.value?.task_id === task.task_id) surfaceLoading.value = false }
}

async function loadCase(caseId) {
  const token = ++generation
  const previousSegmentation = currentCase.value?.segmentation_task_id
  loadingCase.value = true
  clearTimeout(timer)
  segmentation.value = null
  reconstruction.value = null
  tissues.value = null; centerline.value = null; tissueChoice.value = ''
  clearSurface()
  activeTask.value = null
  try {
    const item = (await api.get(`/cases/${caseId}`)).data
    const taskIds = [item.segmentation_task_id, item.reconstruction_task_id, item.active_task_id, item.latest_task_id, item.tissues_task_id, item.centerline_task_id]
    const [tasks, history] = await Promise.all([
      Promise.all(taskIds.map(id => id ? api.get(`/tasks/${id}`).then(r => r.data) : null)),
      api.get(`/cases/${caseId}/versions`).then(result => result.data.versions),
    ])
    if (!mounted || token !== generation) return
    const changed = currentCase.value?.case_id !== caseId
    currentCase.value = item
    staleCase.value = false
    segmentation.value = tasks[0]?.result || null
    tissues.value = tasks[4]?.source_task_id === item.segmentation_task_id ? tasks[4].result : null
    centerline.value = tasks[5]?.source_task_id === item.segmentation_task_id ? tasks[5].result : null
    versions.value = history
    restoreId.value = item.segmentation_task_id || ''
    if (changed || !targets.value.some(target => target.label_id === selectedLabel.value)) selectedLabel.value = tasks[1]?.result?.manifest.label_id || segmentation.value?.target.label_id || 1
    reconstruction.value = !tasks[2] && tasks[1]?.source_task_id === item.segmentation_task_id && tasks[1]?.result?.manifest.label_id === selectedLabel.value ? tasks[1].result : null
    activeTask.value = tasks[2] || tasks[3] || tasks[1] || tasks[0]
    if (reconstruction.value) lod.value = reconstruction.value.manifest.default_lod
    if (changed || previousSegmentation !== item.segmentation_task_id) {
      tissueLabels.value = targets.value.filter(t => t.voxel_count).map(t => t.label_id)
      meshVertices.value = '[]'; meshTranslation.value = '[0,0,0]'; meshFaces.value = '[]'
      restoreParameters(tasks[0]?.result?.segmentation_parameters || (tasks[0]?.kind === 'segmentation' ? tasks[0].parameters : null))
      currentX.value = Math.floor((item.geometry.shape[0] - 1) / 2)
      currentY.value = Math.floor((item.geometry.shape[1] - 1) / 2)
      currentZ.value = segmentation.value?.preview_z_by_label?.[selectedLabel.value] ?? segmentation.value?.preview_z ?? Math.floor((item.geometry.shape[2] - 1) / 2)
    }
    if (changed) {
      discardStrokes()
      editTool.value = 'inspect'
      rebuildAfterEdit = null
      logs.value = []
      localStorage.setItem('med3d-case', caseId)
      const url = new URL(window.location.href)
      url.searchParams.set('case', caseId)
      window.history.replaceState(null, '', url)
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
      addLog(`${taskName(task)}：${task.status}`)
      if (task.error) ElMessage.error(taskErrorMessage(task))
      await loadCase(task.case_id)
      if (currentCase.value?.case_id === task.case_id) activeTask.value = task
      if (task.kind === 'mask-edit' && task.status === 'FAILED' && pending.value.length) {
        editValidation.value = { valid: false, message: `保存失败，草稿已保留：${taskErrorMessage(task)}` }
      }
      await refreshCases()
      if (task.kind === 'mask-edit' && rebuildAfterEdit === task.task_id) {
        rebuildAfterEdit = null
        if (task.status === 'SUCCESS' && currentCase.value?.case_id === task.case_id && selectedTarget.value?.voxel_count) await startReconstruction()
      }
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
    data.append('source_kind', sourceKind.value)
    data.append('source_name', sourceName.value)
    data.append('source_url', sourceUrl.value)
    data.append('source_license', sourceLicense.value)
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
  if (!currentCase.value || busy.value || uploading.value || pending.value.length) return
  const caseId = currentCase.value.case_id, token = generation
  submitting.value = true
  try {
    const parameters = { method: method.value, fill_holes: method.value === 'organs-ai' ? false : fillHoles.value, keep_components: method.value === 'organs-ai' ? null : keepComponents.value }
    if (!isAi.value) Object.assign(parameters, { lower: lower.value, upper: upper.value, label_id: originalParameters.value.label_id ?? 1, label_name: originalParameters.value.label_name || 'target' })
    else parameters.device = originalParameters.value.device || 'cpu'
    if (method.value === 'organs-ai') parameters.ai_targets = aiTargets.value
    if (method.value === 'region-grow') {
      parameters.seeds_ras_mm = JSON.parse(seedsText.value)
      parameters.exclude_seeds_ras_mm = JSON.parse(excludeSeedsText.value)
      parameters.connectivity = connectivity.value
      if (maxVolumeMm3.value != null) parameters.max_volume_mm3 = maxVolumeMm3.value
    }
    const task = (await api.post(`/cases/${caseId}/segment`, parameters)).data
    if (token !== generation) return
    activeTask.value = task
    openPanel('status')
    clearSurface()
    reconstruction.value = null
    addLog(`分割任务已进入计算队列：${task.task_id.slice(0, 8)}`)
    pollTask(task.task_id, token)
  } catch (error) { fail(error) }
  finally { submitting.value = false }
}

async function startReconstruction() {
  if (!selectedTarget.value?.voxel_count || busy.value || uploading.value || pending.value.length) return
  const caseId = currentCase.value.case_id, token = generation
  submitting.value = true
  try {
    const task = (await api.post(`/cases/${caseId}/reconstruct`, { smoothing_iterations: smoothing.value, source_task_id: currentCase.value.segmentation_task_id, label_id: selectedLabel.value })).data
    if (token !== generation) return
    activeTask.value = task
    openPanel('status')
    clearSurface()
    reconstruction.value = null
    addLog('三维重建已进入计算队列')
    pollTask(task.task_id, token)
  } catch (error) { fail(error) }
  finally { submitting.value = false }
}

async function startAnalysis(kind) {
  const caseId = currentCase.value.case_id, token = generation
  submitting.value = true
  try {
    const parameters = { source_task_id: currentCase.value.segmentation_task_id }
    if (kind === 'centerline') parameters.label_id = selectedLabel.value
    else parameters.label_ids = tissueLabels.value
    const task = (await api.post(`/cases/${caseId}/${kind}`, parameters)).data
    if (token !== generation) return
    activeTask.value = task
    addLog(`${taskName(task)}已进入队列，保留源掩膜与已有模型`)
    pollTask(task.task_id, token)
  } catch (error) {
    if (error.response?.status === 409) await checkCaseVersionAfterConflict(caseId, token)
    fail(error)
  } finally { submitting.value = false }
}

function queueComponents() {
  queueStroke({ pointsUV: [], operation: { op: 'components', label_id: selectedLabel.value,
    keep_components: componentKeep.value, min_volume_mm3: componentMin.value, max_volume_mm3: 1000000 } })
}

async function startMeshEdit() {
  const caseId = currentCase.value.case_id, token = generation
  submitting.value = true
  try {
    const faces = JSON.parse(meshFaces.value)
    const parameters = { source_task_id: currentCase.value.segmentation_task_id, source_model_task_id: currentCase.value.reconstruction_task_id,
      vertex_indices: JSON.parse(meshVertices.value), translation_ras_mm: JSON.parse(meshTranslation.value), face_indices: faces, remove_faces: Boolean(faces.length) }
    const task = (await api.post(`/cases/${caseId}/mesh-edits`, parameters)).data
    if (token !== generation) return
    activeTask.value = task
    addLog('模型编辑另存新版本；源掩膜保留，失败则保留原模型')
    pollTask(task.task_id, token)
  } catch (error) {
    if (error.response?.status === 409) await checkCaseVersionAfterConflict(caseId, token)
    fail(error)
  } finally { submitting.value = false }
}

function queueStroke(stroke) {
  if (pending.value.length >= 50) return ElMessage.warning('请先保存当前笔划，每批最多 50 笔。')
  pending.value.push({ ...stroke, context: editContext.value })
  redo.value = []
}
function undoStroke() { if (pending.value.length) redo.value.push(pending.value.pop()) }
function redoStroke() {
  if (redo.value.at(-1)?.context !== editContext.value) return discardStrokes()
  pending.value.push(redo.value.pop())
}
function discardStrokes() { pending.value = []; redo.value = [] }
function removeStroke(index) { pending.value.splice(index, 1); redo.value = [] }
watch(pending, () => { editValidation.value = null }, { deep: true, flush: 'sync' })
watch(editContext, discardStrokes, { flush: 'sync' })

async function changeTarget() {
  clearSurface()
  reconstruction.value = null
  currentZ.value = segmentation.value?.preview_z_by_label?.[selectedLabel.value] ?? currentZ.value
  if (qualityFailure.value) void loadSurfacePreview(activeTask.value, generation)
  if (currentCase.value?.reconstruction_task_id) {
    const token = generation, label = selectedLabel.value
    try {
      const task = (await api.get(`/tasks/${currentCase.value.reconstruction_task_id}`)).data
      if (token === generation && label === selectedLabel.value && task.source_task_id === currentCase.value.segmentation_task_id && task.result.manifest.label_id === label) {
        reconstruction.value = task.result
        lod.value = task.result.manifest.default_lod
      }
    } catch (error) { if (token === generation) fail(error) }
  }
}

async function submitMaskEdit(parameters) {
  const caseId = currentCase.value.case_id, token = generation
  submitting.value = true
  try {
    const task = (await api.post(`/cases/${caseId}/mask-edits`, { source_task_id: currentCase.value.segmentation_task_id, ...parameters })).data
    if (token !== generation) return
    activeTask.value = task
    reconstruction.value = null
    clearSurface()
    if (autoRebuild.value) rebuildAfterEdit = task.task_id
    addLog('修正另存为新版本；成功后旧模型失效')
    pollTask(task.task_id, token)
  } catch (error) {
    if (token !== generation) return
    editValidation.value = { valid: false, message: `保存未提交，草稿已保留：${errorMessage(error)}` }
    if (error.response?.status === 409) await checkCaseVersionAfterConflict(caseId, token)
    fail(error)
  }
  finally { submitting.value = false }
}
async function saveEdits() {
  await validateEdits(true)
}
async function validateEdits(saveAfterCheck = false) {
  if (!pending.value.length || busy.value) return
  if (pending.value.some(stroke => stroke.context !== editContext.value)) {
    discardStrokes()
    return ElMessage.warning('笔划所属的器官、切片或版本已变化，请重新绘制。')
  }
  const token = generation, context = editContext.value, caseId = currentCase.value.case_id
  const parameters = { source_task_id: currentCase.value.segmentation_task_id, operations: pending.value.map(stroke => stroke.operation) }
  submitting.value = true
  try {
    const result = (await api.post(`/cases/${caseId}/mask-edits/validate`, parameters)).data
    if (token !== generation || context !== editContext.value) return
    editValidation.value = { valid: true, counts: result.operation_changed_voxels, message: `检查通过：最终改变 ${result.changed_voxels} 个体素，尚未保存。` }
    if (saveAfterCheck) await submitMaskEdit(parameters)
  } catch (error) {
    if (token !== generation || context !== editContext.value) return
    editValidation.value = { valid: false, message: errorMessage(error), operationIndex: error.response?.data?.detail?.operation_index }
    if (error.response?.status === 409) await checkCaseVersionAfterConflict(caseId, token)
    fail(error)
  } finally { submitting.value = false }
}
async function checkCaseVersionAfterConflict(caseId, token) {
  try {
    const item = (await api.get(`/cases/${caseId}`)).data
    if (token === generation && item.segmentation_task_id !== currentCase.value?.segmentation_task_id) markCaseStale()
  } catch { /* The next write still checks source_task_id. */ }
}
async function restoreVersion() { await submitMaskEdit({ restore_task_id: restoreId.value }) }

async function downloadScreenshotReport() {
  const taskId = currentCase.value.reconstruction_task_id, token = generation, label = selectedLabel.value
  reporting.value = true
  try {
    const screenshot = meshViewer.value.getScreenshot()
    const response = await api.post(`/tasks/${taskId}/report`, { screenshot_base64: screenshot }, { responseType: 'blob' })
    if (token !== generation || selectedLabel.value !== label || currentCase.value.reconstruction_task_id !== taskId) return
    const url = URL.createObjectURL(response.data)
    const link = document.createElement('a')
    link.href = url
    link.download = `MedRecon-${currentCase.value.case_id.slice(0, 8)}-${selectedTarget.value.name}.docx`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    addLog('已下载当前模型的截图报告，包含来源、掩膜版本与质量检查范围')
  } catch (error) {
    if (error.response?.data instanceof Blob) {
      try { error.response.data = JSON.parse(await error.response.data.text()) } catch { /* Keep the original download error. */ }
    }
    fail(error)
  } finally { reporting.value = false }
}

onMounted(async () => {
  window.addEventListener('focus', checkCaseVersion)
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
onBeforeUnmount(() => { mounted = false; ++generation; clearTimeout(timer); window.removeEventListener('focus', checkCaseVersion) })
</script>

<style>
:root { --el-color-primary: #3f7ca6; --el-color-success: #398c79; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Microsoft YaHei', sans-serif; color: #263746; background: #eef3f7; font-size: 14px; }
* { box-sizing: border-box; }
body { margin: 0; }
.app-container { height: 100dvh; min-height: 400px; display: flex; flex-direction: column; gap: 8px; padding: 10px; background: #eef3f7; overflow: hidden; }
.app-container > .el-alert { flex: 0 0 auto; }
.case-bar { display: flex; flex: 0 0 auto; gap: 16px; min-width: 0; padding: 0 6px; color: #526b7e; font-size: 12px; }
.case-bar span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.case-bar .research-notice { color: #8b6108; }
.ribbon-shell { flex: 0 0 auto; display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 10px; padding: 10px 14px; border: 1px solid #ccd9e3; border-radius: 7px; background: #f8fbfd; }
.ribbon-title { display: flex; align-items: center; gap: 16px; min-width: 0; }
.logo { display: flex; align-items: center; gap: 12px; }
.logo h1 { font-size: 20px; color: #235575; margin: 0; }
.badge, .ribbon-case { color: #63798a; font-size: 12px; }
.ribbon-case { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.header-tools { grid-column: 2; grid-row: 1; display: flex; align-items: center; gap: 10px; }
.ribbon-bar { grid-column: 1 / -1; display: flex; gap: 8px; overflow-x: auto; padding-bottom: 2px; }
.ribbon-button { display: flex; align-items: center; flex: 0 0 auto; gap: 7px; min-height: 36px; padding: 6px 12px; border: 1px solid #cbd8e1; border-radius: 5px; color: #37546a; background: white; cursor: pointer; font-size: 13px; }
.ribbon-button:hover:not(:disabled), .ribbon-button.selected { border-color: #468db4; background: #e1f1fa; color: #18577f; }
.ribbon-button:disabled { opacity: .45; cursor: not-allowed; }
button:focus-visible, summary:focus-visible { outline: 2px solid #3d9ccc; outline-offset: 2px; }
.step-number { font-size: 11px; color: #6b8b9e; }
.layout-button { margin-left: auto; }
.workspace-grid { display: grid; position: relative; flex: 1; min-height: 0; grid-template-columns: minmax(0, 1fr) 320px; gap: 8px; }
.workspace-grid.inspector-hidden { grid-template-columns: minmax(0, 1fr); }
.workspace-grid > aside { grid-column: 2; grid-row: 1; min-height: 0; overflow-y: auto; scrollbar-width: thin; border: 1px solid #d1dde5; border-radius: 6px; background: var(--el-bg-color, #fff); }
.inspector-head { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; justify-content: space-between; padding: 6px 12px; background: #edf4f8; border-bottom: 1px solid #d1dde5; font-size: 14px; }
.inspector-target { padding: 0 14px 12px; border-bottom: 1px solid #d1dde5; }
.viewport-main { grid-column: 1; grid-row: 1; min-width: 0; min-height: 0; }
.view-grid { display: grid; height: 100%; min-height: 0; grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-rows: repeat(2, minmax(0, 1fr)); gap: 8px; }
.view-grid.has-focus { grid-template-columns: 1fr; grid-template-rows: 1fr; }
.pane-footer > span { white-space: nowrap; }
.pane-footer .el-slider { flex: 1; min-width: 30px; --el-slider-height: 3px; --el-slider-button-size: 12px; --el-slider-button-wrapper-size: 28px; --el-slider-button-wrapper-offset: -12.5px; }
.slice-view-body { position: absolute; inset: 0; }
.slice-view-body .slice-editor { display: block; width: 100%; height: 100%; min-height: 0; background: transparent; overflow: hidden; }
.slice-view-body .slice-editor img { display: block; width: 100%; height: 100%; max-height: none; object-fit: contain; }
.view-pane .pane-image .mesh-viewer { position: absolute; inset: 0; width: 100%; height: 100%; border-radius: 0; }
.viewport-message { position: absolute; inset: 0; display: grid; place-content: center; padding: 20px; text-align: center; color: #9cb0c1; font-size: 13px; }
.view-warning { color: #f3cd77; }
.flip-content { transform: scaleX(-1); }
.custom-card { margin-bottom: 12px; border-color: #d1dde5; border-radius: 8px; }
.custom-card > .el-card__header { padding: 12px 14px; background: #f8fbfd; }
.custom-card > .el-card__body { padding: 14px; }
.workspace-grid > aside > .custom-card:last-child { margin-bottom: 0; }
.card-header { border-left: 4px solid #4c9ac9; padding-left: 9px; color: #315870; font-size: 14px; font-weight: 600; }
label:not(.el-checkbox):not(.el-switch) { display: block; margin: 12px 0 6px; font-size: 12px; }
.custom-card > .el-card__body > .field-label:first-child { margin-top: 0; }
.el-select, .el-input-number { width: 100%; }
.form-row { display: flex; flex-wrap: wrap; gap: 10px; }
.form-row > div { flex: 1; min-width: 100px; }
.action-btn { width: 100%; height: 38px; margin: 12px 0 0 !important; }
.upload-control { position: relative; display: block; padding: 11px; border: 1px dashed #4c9ac9; border-radius: 6px; color: #3179a6; background: #f0f7fc; text-align: center; }
.upload-control input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.hint { overflow-wrap: anywhere; margin: 8px 0; color: #66788b; font-size: 12px; line-height: 1.65; }
.case-geometry { margin: 8px 0 0; }
.settings-section, .version-tree { margin-top: 10px; padding-top: 10px; border-top: 1px solid #e1e9ef; }
.settings-section > summary, .version-tree > summary { color: #456078; font-size: 12px; line-height: 1.6; cursor: pointer; }
.settings-section > summary:hover, .version-tree > summary:hover { color: var(--el-color-primary); }
.settings-section[open] > summary { margin-bottom: 8px; }
.settings-section .download-row { margin-top: 8px; }
.stat-box { display: flex; flex-wrap: wrap; gap: 18px; }
.stat-box span { color: #66788b; font-size: 12px; }
.stat-box strong { display: block; margin-top: 4px; color: #3179a6; font-size: 20px; }
.stat-box small { font-size: 11px; }
.log-container { max-height: 160px; overflow-y: auto; font-size: 11px; line-height: 1.65; overflow-wrap: anywhere; }
time { color: #8091a2; }
.slice-toolbar, .render-controls { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; font-size: 12px; }
.window-controls { max-width: 360px; margin-bottom: 12px; }
.edit-toolbar, .history-controls { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; margin: 10px 0; }
.edit-toolbar .el-button + .el-button, .history-controls .el-button + .el-button { margin-left: 0; }
.edit-toolbar .el-select { width: 145px; }
.edit-toolbar label { max-width: 130px; margin: 0 !important; }
.history-controls .el-select { flex: 1; min-width: 150px; }
.draft-list { max-height: 135px; padding-left: 24px; overflow-y: auto; font-size: 12px; }
.draft-list li { padding: 3px 0; }
.render-controls { margin: 10px 0; gap: 8px; }
.render-controls .el-select { width: 90px; }
.render-controls .el-slider { width: 85px; }
.quality-panel { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.download-row { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 12px; }
.download-row a { padding: 6px 8px; border: 1px solid #b4d4e7; border-radius: 5px; color: #276d98; font-size: 12px; text-decoration: none; }
.download-row a:hover { background: #edf6fc; }
.capture-report { max-width: 100%; height: auto; min-height: 30px; margin-top: 12px; padding: 6px 9px; line-height: 1.5; white-space: normal; }
.error-text { color: #b23b36; font-size: 12px; }
.dark-mode { --el-bg-color: #1a222c; --el-fill-color-blank: #1a222c; --el-text-color-primary: #e2e8f0; --el-text-color-regular: #cbd5e1; --el-border-color: #3a4b5d; --el-border-color-light: #3a4b5d; --el-border-color-lighter: #3a4b5d; --el-fill-color-light: #253342; --el-fill-color: #2c3c4b; --el-disabled-bg-color: #202c38; --el-disabled-text-color: #8da1b5; --el-color-info: #bdcbd7; background: #121820; color: #e2e8f0; }
.dark-mode .ribbon-shell { border-color: #3a4b5d; background: #1b2732; }
.dark-mode .custom-card { border-color: #3a4b5d; background: #1a222c; color: #e2e8f0; }
.dark-mode .custom-card > .el-card__header { background: #1e2935; }
.dark-mode .inspector-head { border-color: #3a4b5d; color: #b8cede; background: #1e2935; }
.dark-mode .settings-section, .dark-mode .version-tree { border-color: #3a4b5d; }
.dark-mode summary, .dark-mode .card-header { color: #b8cede; }
.dark-mode .hint, .dark-mode .stat-box span { color: #a8bbcd; }
.dark-mode .upload-control { color: #b4d4e7; background: #223344; }
.dark-mode .download-row a, .dark-mode .stat-box strong { color: #8fc4e5; }
@media (max-width: 1050px) {
  .workspace-grid { grid-template-columns: minmax(0, 1fr); }
  .workspace-grid > aside { position: absolute; z-index: 5; top: 0; right: 0; bottom: 0; width: min(340px, 90%); box-shadow: -8px 0 24px #0004; }
  .ribbon-case, .badge { display: none; }
}
@media (max-width: 600px) {
  .app-container { padding: 4px; gap: 4px; }
  .ribbon-shell { padding: 6px; gap: 5px; }
  .ribbon-button { padding: 5px 8px; }
  .view-grid { gap: 4px; }
  .header-tools .el-tag { display: none; }
}
</style>
