from fastapi import APIRouter
from backend.app.schemas.volume import VolumeStatsResponse
from backend.app.services.pipeline_service import get_volume_stats

router = APIRouter()

@router.get("/cases/{case_id}/volume", response_model=VolumeStatsResponse)
async def get_case_volume(case_id: str):
    """根据文档 7.2 接口清单，获取指定病例体积"""
    # 实际应该是查数据库，这里演示直接调用业务逻辑
    mask_path = "workspace/mask.nii.gz" 
    stats = get_volume_stats(mask_path)
    return VolumeStatsResponse(volume_ml=stats["volume_ml"], voxel_count=stats["voxels"])