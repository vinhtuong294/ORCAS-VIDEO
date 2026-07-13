"""Tầng quyết định (SPEC mục 6) + output (mục 7).

Luồng: data -> features.compute_cluster_frame -> prob (model) -> decide() -> output.

- decide()/compute_bottleneck_stage() là HÀM THUẦN, không phụ thuộc DB -> test
  được trực tiếp (SPEC acceptance #4, #5).
- Ngưỡng lấy từ decision_config.yaml (SPEC mục 8), không hardcode.
- Model hiện tại (LogReg cũ) giữ làm BASELINE cho 'score'. Model leak-free mới
  sẽ thay khi thắng out-of-time (xem train_eval.py, SPEC mục 5).
"""

import os
import logging
import traceback
from datetime import datetime

import numpy as np
import pandas as pd
import joblib

from services.config_loader import load_config
from services import features as F

# --- Mã quyết định (giữ tương thích enum frontend hiện có) ---
DEC_PUSH = "CONTINUE_UP_VIDEO"      # PUSH
DEC_ITER = "ITERATE_MORE_VIDEO"     # ITERATING
DEC_STOP = "STOP_UP_VIDEO"          # STOP
DEC_TEST = "TEST_BY_MAX_VIEW"       # TEST (MAX VIEW)
DEC_WARN = "WARNING_UNDER_UPLOADED"  # WARNING
DEC_PENDING = "PENDING"             # PENDING
DEC_DORMANT = "DORMANT_OLD_VIDEO"   # video cũ đã nguội -> ẩn khỏi danh sách
DEC_STOPPED = "STOPPED_PUSHING"     # áo chưa win + seller đã ngừng đăng -> "Đã dừng đẩy"
DEC_PUSH_PAUSED = "PUSH_NO_UPLOAD"  # tín hiệu tốt, dừng ngắn (3–14 ngày) → nên push lại
DEC_ORGANIC     = "ORGANIC_ORDERS"  # tín hiệu tốt, dừng dài (>14 ngày) → ra đơn tự nhiên

# --- Legacy model (baseline 'score') ---
_MODEL_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "video_push_model.joblib")
LEGACY_FEATURES = [
    "VV", "Likes", "video_count", "vv_per_video", "sold_per_video",
    "Click-through rate (Video)", "V-to-L rate", "Video Finish Rate",
    "Click-to-order rate (Video)", "vv_growth", "sold_growth",
]
# Model leak-free mới (nếu train_eval đã ship). Ưu tiên dùng nếu có.
_NEW_MODEL_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "video_push_model_v2.joblib")
try:
    _new_model = joblib.load(_NEW_MODEL_PATH) if os.path.exists(_NEW_MODEL_PATH) else None
    if _new_model is not None:
        logging.info("Đã load model leak-free v2.")
except Exception as e:  # pragma: no cover
    logging.error("Lỗi load model v2: %s", e)
    _new_model = None

# Legacy model chỉ là FALLBACK -> load lười, chỉ khi chưa có v2 (tránh cảnh báo
# lệch phiên bản sklearn khi v2 đã active).
_legacy_model = None
_legacy_loaded = False


def _get_legacy_model():
    global _legacy_model, _legacy_loaded
    if not _legacy_loaded:
        _legacy_loaded = True
        try:
            _legacy_model = joblib.load(_MODEL_PATH)
        except Exception as e:  # pragma: no cover
            logging.error("Không load được legacy model (%s): %s", _MODEL_PATH, e)
            _legacy_model = None
    return _legacy_model


# =====================================================================
# RULE THUẦN (test được)
# =====================================================================
def compute_bottleneck_stage(c, cfg):
    """Xác định điểm nghẽn theo thứ tự content -> product -> offer -> scale (6.2)."""
    if c["best_video_vv"] < cfg["VV_MIN"] or c["finish_rate"] < cfg["FINISH_MIN"]:
        return "content"
    if c["product_ctr"] < cfg["CTR_MIN"]:
        return "product"
    if c["ctor_lag"] < cfg["CTOR_MIN"]:
        return "offer"
    return "scale"


def decide(c, prob, cfg):
    """Trả (decision, confidence, bottleneck_stage, reason) theo pseudocode 6.3.

    `c` là dict 1 cụm với các khoá: exposure, video_count, days_active,
    sold_in_window, pass_videos, best_video_vv, best_video_orders, product_ctr,
    ctor_lag, finish_rate, stage.
    """
    reasons = cfg["REASON_BY_STAGE"]
    bottleneck = compute_bottleneck_stage(c, cfg)

    # B1 — Gate dữ liệu (sửa lỗi WARNING/STOP trên dữ liệu rỗng)
    if c["exposure"] < cfg["MIN_EXPOSURE"] and c["video_count"] < cfg["MIN_VIDEOS"]:
        return DEC_PENDING, "low", bottleneck, "Chưa đủ dữ liệu để kết luận — chờ thêm."

    confidence = "high" if c["exposure"] >= cfg["HIGH_EXPOSURE"] else "medium"

    # B2 — Đã bán trong cửa sổ
    if c["sold_in_window"] > 0:
        if prob >= cfg["PUSH_TH"] and c["pass_videos"] >= 1:
            return DEC_PUSH, confidence, bottleneck, \
                "Đang bán tốt — làm thêm video & thêm creator."
        if prob >= cfg["ITER_TH"]:
            return DEC_ITER, confidence, bottleneck, reasons[bottleneck]
        return DEC_STOP, confidence, bottleneck, \
            "Có bán nhưng tín hiệu yếu — nên dừng / đổi hướng."

    # B3 — Chưa bán: giai đoạn test (stage mới)
    if c["stage"] == "new" and c["days_active"] <= cfg["TEST_DAYS"] \
            and c["video_count"] < cfg["TEST_MAX_VIDS"]:
        breakout = (c["best_video_vv"] >= cfg["BREAKOUT_VV"]) and \
                   (c["product_ctr"] >= cfg["CTR_MIN"])
        if prob >= cfg["PUSH_TH"] or breakout:
            return DEC_TEST, confidence, bottleneck, \
                "View tốt nhưng chưa có đơn — chạy thêm để thử."
        return DEC_PENDING, confidence, bottleneck, "Chưa đủ tín hiệu — tiếp tục test."

    # B4 — Chưa bán: đã qua giai đoạn test
    if prob >= cfg["PUSH_TH"]:
        return DEC_ITER, confidence, bottleneck, reasons[bottleneck]
    if prob >= cfg["ITER_TH"]:
        return DEC_PENDING, confidence, bottleneck, \
            "Có tín hiệu nhưng chưa chắc — theo dõi thêm."
    if c["video_count"] >= cfg["STOP_MIN_VIDS"]:
        return DEC_STOP, confidence, bottleneck, \
            "Nhiều video, tiềm năng thấp kéo dài — nên dừng / đổi hướng."
    return DEC_WARN, confidence, bottleneck, "Ít video, tín hiệu yếu — kiểm tra lại."


def classify_activity(c, cfg):
    """Phân loại độ tươi của cụm: 'active' | 'dormant' | 'revived' (HÀM THUẦN).

    - 'active'  : còn mới (chưa quá STALE_DAYS) HOẶC video cũ nhưng vẫn còn hoạt
                  động -> đánh giá & hiển thị bình thường.
    - 'revived' : video cũ nhưng GẦN ĐÂY bùng phát (1 video >= REVIVE_VV view/ngày
                  HOẶC có đơn trở lại) -> hiện lại + gắn nhãn lại.
    - 'dormant' : video cũ + gần đây gần như không còn hoạt động -> ẩn khỏi danh sách.
    """
    days_active = c.get("days_active", 0) or 0
    if days_active < cfg.get("STALE_DAYS", 30):
        return "active"
    recent_best_vv = c.get("recent_best_vv", 0.0) or 0.0
    recent_sold = c.get("recent_sold", 0.0) or 0.0
    recent_vv = c.get("recent_vv", 0.0) or 0.0
    revive_vv = cfg.get("REVIVE_VV", 500)

    # Có tín hiệu vọt gần đây? (1 video view vọt HOẶC có đơn trở lại)
    recent_spike = recent_best_vv >= revive_vv or recent_sold > 0
    if recent_spike:
        # Chỉ là "bùng phát TRỞ LẠI" nếu giai đoạn TRƯỚC đó im ắng
        # (chưa từng có video vọt và chưa từng bán). Nếu trước đó vẫn đều
        # -> chỉ là sản phẩm còn sống bình thường, không gắn nhãn bùng phát.
        was_quiet_before = (c.get("prior_best_vv", 0.0) or 0.0) < revive_vv \
            and (c.get("prior_sold", 0.0) or 0.0) == 0
        return "revived" if was_quiet_before else "active"

    # Đã nguội: gần đây gần như không có view và không có đơn
    if recent_vv <= cfg.get("DORMANT_MAX_VV", 30):
        return "dormant"
    return "active"


# =====================================================================
# Legacy model prob (baseline score)
# =====================================================================
def _legacy_prob(df, as_of_date, keys_df):
    """Tính prob baseline từ legacy model trên snapshot mới nhert <= T.

    Trả Series prob theo index của keys_df (user_name, shop_name, product_id).
    """
    legacy = _get_legacy_model()
    if legacy is None:
        return pd.Series(0.0, index=keys_df.index)

    obs = df[pd.to_datetime(df["report_date"]).dt.date <= as_of_date].copy()
    obs = F.add_velocity(obs)
    if "product_id" not in obs.columns or obs["product_id"].isna().all():
        obs["product_id"] = obs["product"].apply(F.extract_product_id)
    obs["product_id"] = obs["product_id"].fillna(obs["product"].astype(str))
    last = obs[pd.to_datetime(obs["report_date"]).dt.date == as_of_date]
    if last.empty:
        last = obs

    g = last.groupby(["user_name", "shop_name", "product_id"])
    lf = g.agg(
        VV=("vv", "sum"),
        Likes=("likes", "sum"),
        video_count=("video_id", "nunique"),
        Video_items_sold=("video_items_sold", "sum"),
        **{"Click-through rate (Video)": ("click_through_rate", "mean")},
        **{"V-to-L rate": ("v_to_l_rate", "mean")},
        **{"Video Finish Rate": ("video_finish_rate", "mean")},
        **{"Click-to-order rate (Video)": ("click_to_order_rate", "mean")},
        vv_growth=("vv_growth", "mean"),
    )
    lf["vv_per_video"] = F.safe_div(lf["VV"], lf["video_count"])
    lf["sold_per_video"] = F.safe_div(lf["Video_items_sold"], lf["video_count"])
    lf["sold_growth"] = 0.0

    X = lf.reindex(columns=LEGACY_FEATURES, fill_value=0).replace([np.inf, -np.inf], 0).fillna(0)
    try:
        probs = legacy.predict_proba(X)[:, 1]
    except Exception as e:  # pragma: no cover
        logging.error("Legacy predict_proba lỗi: %s", e)
        probs = np.zeros(len(X))
    lf["__prob"] = probs

    idx = keys_df.set_index(["user_name", "shop_name", "product_id"]).index
    return pd.Series(lf["__prob"].reindex(idx).fillna(0.0).values, index=keys_df.index)


def _model_prob(cluster_df, df, as_of_date):
    """Prob ưu tiên model leak-free v2; fallback legacy."""
    if _new_model is not None:
        try:
            X = F.build_model_matrix(cluster_df).values
            return pd.Series(_new_model.predict_proba(X)[:, 1], index=cluster_df.index)
        except Exception as e:  # pragma: no cover
            logging.error("Model v2 predict lỗi -> fallback legacy: %s", e)
    return _legacy_prob(df, as_of_date, cluster_df)


# =====================================================================
# Orchestrator
# =====================================================================
def run_prediction(df: pd.DataFrame, target_date=None) -> pd.DataFrame:
    try:
        cfg = load_config()
        logging.info("--- RUNNING PREDICTION V3 (target=%s) ---", target_date)
        if df.empty:
            return pd.DataFrame()

        df = df.copy()
        df["report_date"] = pd.to_datetime(df["report_date"]).dt.date

        # Mốc quyết định T
        if target_date:
            try:
                last_date = datetime.strptime(target_date, "%Y-%m-%d").date()
            except Exception:
                last_date = df["report_date"].max()
        else:
            last_date = df["report_date"].max()
        logging.info("Decision date: %s", last_date)

        cluster_df = F.compute_cluster_frame(df, last_date, cfg)
        if cluster_df.empty:
            return pd.DataFrame()

        # prob (score)
        cluster_df["score"] = _model_prob(cluster_df, df, last_date).values

        # decide
        out_rows = []
        for r in cluster_df.itertuples(index=False):
            c = r._asdict()
            decision, confidence, bottleneck, reason = decide(c, c["score"], cfg)

            # Cổng lọc độ tươi: ẩn video cũ đã nguội, đánh dấu video bùng phát lại.
            activity_state = classify_activity(c, cfg)
            is_revived = activity_state == "revived"
            if activity_state == "dormant":
                decision = DEC_DORMANT
                reason = "Video cũ, gần đây gần như không còn hoạt động — đã ẩn khỏi danh sách."
            elif is_revived:
                reason = "🔥 Bùng phát trở lại — " + reason
            else:
                # Ý định seller: không đăng video mới > NO_UPLOAD_DAYS ngày -> đã ngừng đẩy.
                days_no_upload = c.get("days_since_last_upload", 0) or 0
                no_upload      = cfg.get("NO_UPLOAD_DAYS", 3)
                pause_days     = cfg.get("UPLOAD_PAUSE_DAYS", 14)
                stopped_short  = no_upload < days_no_upload <= pause_days
                stopped_long   = days_no_upload > pause_days
                if stopped_short or stopped_long:
                    if decision == DEC_PUSH:
                        if stopped_short:
                            # Dừng ngắn (3–14 ngày): tín hiệu vẫn tốt, nên push lại sớm.
                            decision = DEC_PUSH_PAUSED
                            reason = "Tín hiệu tốt, dừng đẩy ngắn — nên đăng video mới sớm."
                        else:
                            # Dừng dài (>14 ngày): đang ra đơn tự nhiên, không cần action ngay.
                            decision = DEC_ORGANIC
                            bottleneck = ""
                            reason = f"Ra đơn tự nhiên sau {days_no_upload} ngày không đăng — không cần action ngay."
                    elif decision in (DEC_ITER, DEC_WARN, DEC_STOP, DEC_PENDING):
                        # Chưa win + đã ngừng đẩy -> bỏ gợi ý sửa.
                        decision = DEC_STOPPED
                        bottleneck = ""
                        reason = "Chưa win & seller đã ngừng đăng video — không còn gợi ý sửa."

            # Minh bạch: điểm đã trừ giai đoạn viral cũ để phản ánh hiện tại.
            spike_adjusted = bool(c.get("spike_adjusted", False))
            if spike_adjusted and decision not in (DEC_DORMANT, DEC_STOPPED, DEC_ORGANIC):
                reason = reason + " (điểm đã trừ giai đoạn viral cũ — phản ánh hiệu suất hiện tại)"

            out_rows.append({
                "user_name": c["user_name"],
                "shop_name": c["shop_name"],
                "creator_name": c["creator_name"],
                "product": c["product"],
                "product_id": c["product_id"],
                "last_report_date": last_date,
                "days_observed": int(c["days_active"]),
                "total_videos": int(c["video_count"]),
                "total_items_sold": int(c["sold_in_window"]),
                "avg_vv": float(c["avg_vv"]),
                # output mới (SPEC mục 7)
                "score": float(c["score"]),
                "avg_prob_push": float(c["score"]),  # giữ tên cũ cho FE
                "confidence": confidence,
                "ctr": float(c["product_ctr"]),
                "ctor": float(c["ctor_lag"]),
                "best_video_vv": int(c["best_video_vv"]),
                "bottleneck_stage": bottleneck,
                "reason": reason,
                "final_decision": decision,
                # freshness gate
                "activity_state": activity_state,
                "is_revived": is_revived,
                "recent_vv": float(c.get("recent_vv", 0.0) or 0.0),
                "recent_sold": float(c.get("recent_sold", 0.0) or 0.0),
                "spike_adjusted": spike_adjusted,
            })

        return pd.DataFrame(out_rows)

    except Exception:
        logging.error("CRITICAL ERROR: %s", traceback.format_exc())
        return pd.DataFrame()
