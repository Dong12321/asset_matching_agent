from pydantic import BaseModel, Field


class TagRequest(BaseModel):
    modelIDList: list[str]
    save_to_db: bool = Field(default=True, description="是否将打标结果入库（向量库），默认 True")
    sync_to_platform: bool = Field(default=True, description="是否同步打标结果到资产管理平台，默认 True")


class TagResult(BaseModel):
    model_id: str
    success: bool
    error: str = ""


class TagBatchResponse(BaseModel):
    batch_id: str = Field(description="批次ID，用于溯源查询")
    total: int
    success: int
    failed: int
    results: list[TagResult] = []
