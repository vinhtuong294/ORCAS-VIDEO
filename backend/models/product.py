from pydantic import BaseModel
from typing import List, Optional


class ProductDecision(BaseModel):
    user_name: str
    shop_name: str
    creator_name: str
    product: str
    avg_prob_push: float
    last_report_date: str
    days_observed: int
    total_videos: int
    total_items_sold: int
    avg_vv: float
    final_decision: str
    # --- Cột mới từ logic model (port từ thanhthuylogic) ---
    product_id: str = ""
    score: float = 0.0
    confidence: str = "low"          # {low, medium, high}
    ctr: float = 0.0                 # product_ctr
    ctor: float = 0.0                # ctor_lag
    best_video_vv: int = 0
    bottleneck_stage: str = ""       # {content, product, offer, scale}
    reason: str = ""
    # --- Cổng lọc độ tươi ---
    activity_state: str = "active"   # {active, dormant, revived}
    is_revived: bool = False         # video cũ vừa bùng phát trở lại
    recent_vv: float = 0.0           # tổng VV trong cửa sổ gần đây
    recent_sold: float = 0.0         # đơn trong cửa sổ gần đây (RECENT_WINDOW_DAYS)
    spike_adjusted: bool = False     # score đã trừ ngày viral cũ (phản ánh hiện tại)


class PredictionResponse(BaseModel):
    results: List[ProductDecision]
    status: str = "ready"
    updating: bool = False
    data_version: int = 0
    generated_version: int = -1
    generated_at: Optional[str] = None
    duration_ms: Optional[float] = None
    result_count: int = 0
    error: Optional[str] = None

class DeleteRequest(BaseModel):
    creator_name: str
    report_date: str

class ShopCreate(BaseModel):
    shop_name: str
    user_name: str
    status: str = "active"
