from pydantic import BaseModel

class VolumeResponse(BaseModel):
    volume_ml: float
    voxels: int

class TaskResponse(BaseModel):
    task_id: str
    status: str
    message: str