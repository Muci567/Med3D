import sys, os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import streamlit as st
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path
import plotly.graph_objects as go
import trimesh
import datetime
import time

# 引入队友和你的服务层
from backend.app.services.pipeline_service import run_auto_segmentation, get_volume_stats, edit_mask, build_3d_model
from backend.io_formats.images import read_image
from backend.io_formats.reports.report_gen import generate_report
from backend.algorithms.volume import ImageVolume
from backend.io_formats.images import write_image

# ================= 1. 页面高级美化 =================
st.set_page_config(page_title="MedRecon 医学影像系统", page_icon="🩻", layout="wide", initial_sidebar_state="expanded")

custom_css = """
    <style>
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}
    .stApp { background-color: #f4f6f9; }
    .block-container {
        background-color: white;
        border-radius: 15px;
        padding: 2rem !important;
        box-shadow: 0 4px 20px rgba(0,0,0,0.05);
    }
    .stButton>button { width: 100%; border-radius: 8px; font-weight: bold; }
    [data-testid="stMetricValue"] { font-size: 2.2rem !important; color: #2c3e50; }
    </style>
"""
st.markdown(custom_css, unsafe_allow_html=True)

# 初始化 Session State (重要：用于保存模型路径和历史记录)
if 'mask_history' not in st.session_state:
    st.session_state['mask_history'] = []
if 'current_mesh_path' not in st.session_state:
    st.session_state['current_mesh_path'] = None

WORKSPACE = Path("workspace")
WORKSPACE.mkdir(exist_ok=True)

# ================= 2. 侧边栏：控制中枢 =================
with st.sidebar:
    st.image("https://img.icons8.com/color/96/000000/medical-doctor.png", width=80)
    st.title("MedRecon 控制台")
    
    uploaded_file = st.file_uploader("📂 导入影像数据 (NIfTI)", type=["nii", "gz"])
    
    if uploaded_file is not None:
        file_path = WORKSPACE / uploaded_file.name
        with open(file_path, "wb") as f:
            f.write(uploaded_file.getbuffer())
        st.success("文件已就绪")
        
        st.markdown("---")
        do_preprocess = st.checkbox("启用各向同性重采样 (1mm)", value=True)
        
        if st.button("🚀 启动 AI 自动分割", type="primary"):
            with st.status("正在执行分割任务...", expanded=True) as status:
                st.write("状态: PENDING -> RUNNING")
                if do_preprocess:
                    time.sleep(0.5)
                mask_path = WORKSPACE / "mask.nii.gz"
                run_auto_segmentation(str(file_path), str(mask_path))
                
                # 分割完成后，清空旧的三维模型和历史记录
                st.session_state['mask_history'] = [] 
                st.session_state['current_mesh_path'] = None 
                
                status.update(label="任务完成！状态: SUCCESS", state="complete", expanded=False)
                st.rerun()

    # 数据交付模块
    if os.path.exists(WORKSPACE / "mask.nii.gz"):
        st.markdown("---")
        st.subheader("📄 临床数据交付")
        stats = get_volume_stats(str(WORKSPACE / "mask.nii.gz"))
        
        if st.button("📝 一键生成 Word 规划报告"):
            report_path = WORKSPACE / "MedRecon_Report.docx"
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            case_code = f"CASE-{datetime.datetime.now().strftime('%Y%m%d%H%M')}"
            mock_case_info = {"anon_code": case_code, "body_part": "多学科靶区", "modality": "CT", "timestamp": now_str}
            vol_dict = {"靶区体积": stats["volume_ml"] * 1000.0} 
            mock_measurements = {"最长径": "120.5 mm", "表面积": "450.2 mm²"}
            slice_save_path = WORKSPACE / "current_slice.png"
            
            generate_report(
                case_info=mock_case_info,
                output_path=str(report_path),
                screenshot_path=str(slice_save_path) if slice_save_path.exists() else None,
                measurements=mock_measurements,
                volume_data=vol_dict
            )
            with open(report_path, "rb") as f:
                st.download_button(
                    label="⬇️ 下载报告 (DOCX)",
                    data=f,
                    file_name=f"Report_{case_code}.docx",
                    mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                )

# ================= 3. 主界面：左右对等双屏布局 =================
st.title("🩻 MedRecon 多学科三维分割与重建系统")
st.divider()

if not os.path.exists(WORKSPACE / "mask.nii.gz"):
    st.info("👈 请先在左侧控制台导入影像并启动 AI 分割任务。")
else:
    mask_path = str(WORKSPACE / "mask.nii.gz")
    vol = read_image(mask_path, kind="label")
    data = vol.data
    
    col_2d, col_3d = st.columns(2, gap="large")
    
    # ================== 左侧：二维阅片与交互 ==================
    with col_2d:
        st.subheader("🔍 二维阅片与交互修正")
        
        with st.expander("💡 影像窗宽窗位调节", expanded=False):
            c_w, c_l = st.columns(2)
            window_width = c_w.slider("窗宽 (WW)", 1, 2000, 400)
            window_level = c_l.slider("窗位 (WL)", -1000, 1000, 40)
        
        slice_idx = st.slider("Z 轴切片", 0, data.shape[2]-1, data.shape[2]//2)
        
        fig, ax = plt.subplots(figsize=(6, 6))
        slice_data = data[:, :, slice_idx].copy()
        min_val = window_level - window_width // 2
        max_val = window_level + window_width // 2
        slice_data = np.clip(slice_data, min_val, max_val)
        
        ax.imshow(slice_data, cmap='bone')
        masked_data = np.ma.masked_where(data[:, :, slice_idx] == 0, data[:, :, slice_idx])
        ax.imshow(masked_data, cmap='autumn', alpha=0.5) 
        ax.axis('off')
        st.pyplot(fig)
        
        slice_save_path = WORKSPACE / "current_slice.png"
        fig.savefig(slice_save_path, bbox_inches='tight', dpi=150)

        st.divider()
        st.markdown("**🖌️ 手动精修工具**")
        c1, c2, c3, c4 = st.columns(4)
        x = c1.number_input("X", 0, data.shape[0]-1, data.shape[0]//2)
        y = c2.number_input("Y", 0, data.shape[1]-1, data.shape[1]//2)
        radius = c3.number_input("半径", 1, 20, 5)
        action = c4.selectbox("操作", ["fill (填充)", "erase (擦除)"])
        
        b1, b2 = st.columns(2)
        if b1.button("✏️ 执行修改"):
            st.session_state['mask_history'].append(data.copy())
            act_type = "fill" if "fill" in action else "erase"
            edit_mask(mask_path, slice_idx, x, y, radius, act_type, mask_path)
            
            # 修改了Mask，之前的模型就作废了，需要重新生成
            st.session_state['current_mesh_path'] = None 
            st.rerun()
            
        if b2.button("↩️ 撤销操作"):
            if st.session_state['mask_history']:
                last_data = st.session_state['mask_history'].pop()
                new_vol = ImageVolume(data=last_data, affine=vol.affine, kind="label")
                write_image(new_vol, mask_path)
                st.session_state['current_mesh_path'] = None
                st.rerun()
            else:
                st.warning("无可撤销记录！")

    # ================== 右侧：三维重建与质量检测 ==================
    with col_3d:
        st.subheader("🧊 三维表面重建与质量分析")
        
        # 只有当缓存中没有模型时，才显示生成按钮
        if st.session_state['current_mesh_path'] is None:
            if st.button("🚀 提取三维网格 (Marching Cubes)", type="primary"):
                with st.spinner("算法正在计算等值面..."):
                    try:
                        # 生成并保存到 Session State
                        mesh_path = build_3d_model(mask_path, str(WORKSPACE))
                        st.session_state['current_mesh_path'] = mesh_path
                        st.rerun() # 刷新页面，触发下面的渲染
                    except Exception as e:
                        st.error(f"生成失败: {e}")
            else:
                st.info("👈 点击上方按钮提取三维模型。系统将自动计算表面积、体积并构建水密网格。")

        # 如果缓存中已经有模型了，直接渲染，不再受页面刷新影响！
        if st.session_state['current_mesh_path'] is not None:
            your_mesh = trimesh.load(st.session_state['current_mesh_path'])
            
            # 展示几何属性
            m1, m2, m3 = st.columns(3)
            m1.metric("器官体积", f"{your_mesh.volume / 1000:.1f} mL")
            m2.metric("表面积", f"{your_mesh.area:.0f} mm²")
            m3.metric("面片数", f"{len(your_mesh.faces)}")
            
            st.markdown("---")
            # 颜色选择器（现在随便怎么点，模型都不会消失了）
            mesh_color = st.selectbox("🎨 切换模型材质主题", ["indianred", "gold", "silver", "aliceblue", "lawngreen"], index=0)
            
            vertices = your_mesh.vertices
            faces = your_mesh.faces
            
            fig3d = go.Figure(data=[
                go.Mesh3d(
                    x=vertices[:,0], y=vertices[:,1], z=vertices[:,2],
                    i=faces[:,0], j=faces[:,1], k=faces[:,2],
                    color=mesh_color, opacity=1.0, 
                    lighting=dict(ambient=0.6, diffuse=0.8, specular=0.3, roughness=0.4)
                )
            ])
            camera = dict(eye=dict(x=1.5, y=1.5, z=1.5))
            fig3d.update_layout(
                scene=dict(xaxis_visible=False, yaxis_visible=False, zaxis_visible=False, camera=camera), 
                margin=dict(l=0, r=0, b=0, t=0),
                height=500
            )
            st.plotly_chart(fig3d, use_container_width=True)
            
            with open(st.session_state['current_mesh_path'], "rb") as f:
                st.download_button(
                    label="⬇️ 导出实体模型 (STL 格式)",
                    data=f, 
                    file_name="MedRecon_Model.stl", 
                    mime="application/octet-stream"
                )