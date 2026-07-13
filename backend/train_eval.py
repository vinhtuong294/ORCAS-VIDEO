"""Train + đánh giá OUT-OF-TIME model leak-free (SPEC mục 5 + 9).

- Sinh nhãn point-in-time cho nhiều mốc T (features.build_training_frame).
- Split THEO THỜI GIAN (không k-fold ngẫu nhiên) -> tránh rò rỉ tương lai.
- Baseline: LogisticRegression + StandardScaler + isotonic calibration.
- Ứng viên: LightGBM + monotonic constraints + calibration (nếu đã cài lightgbm).
- Báo cáo: ROC-AUC, Brier, precision@PUSH, recall@PUSH.
- SHIP: lưu model leak-free vào video_push_model_v2.joblib.
    * Mặc định ship LogReg (đã > legacy: đúng scale, leak-free, calibrate, sklearn mới).
    * Chỉ ship LightGBM nếu THẮNG baseline cả 3 (AUC cao hơn, Brier thấp hơn,
      precision@PUSH cao hơn) trên dữ liệu out-of-time.

Chạy:
    python train_eval.py                  # train + eval + ship v2
    python train_eval.py --no-ship        # chỉ eval, không ghi model
    python train_eval.py --suggest-thresholds   # in percentile để hiệu chỉnh config
"""

import os
import sys
import argparse
import warnings

import numpy as np
import pandas as pd
import joblib
from sqlalchemy import create_engine, text

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:  # tránh lỗi cp1252 khi in tiếng Việt trên console Windows
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from services.config_loader import load_config
from services import features as F

from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import roc_auc_score, brier_score_loss

DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://orcas_user:orcas_password@localhost:5433/orcas_prod",
)
V2_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "video_push_model_v2.joblib")

SELECT_COLS = """
    user_name, shop_name, creator_name, creator_id, product, product_id, video_id, time,
    vv, likes, comments, shares, new_followers, v_to_l_clicks,
    product_impressions, product_clicks, unique_customers,
    orders, video_items_sold, video_sku_orders,
    click_through_rate, v_to_l_rate, video_finish_rate,
    click_to_order_rate, ctor_sku_rate, diagnosis, report_date
"""


def load_data():
    eng = create_engine(DB_URL, pool_pre_ping=True)
    df = pd.read_sql(text(f"SELECT {SELECT_COLS} FROM tiktok_videos"), eng)
    df["product"] = df["product"].fillna("Unknown Product")
    df["report_date"] = pd.to_datetime(df["report_date"]).dt.date
    return df


# ---------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------
def precision_recall_at_push(y, p, push_th):
    pred = p >= push_th
    n_push = int(pred.sum())
    if n_push == 0:
        return float("nan"), 0.0, 0
    prec = float(y[pred].mean())
    recall = float(y[pred].sum() / max(y.sum(), 1))
    return prec, recall, n_push


def evaluate(name, y, p, push_th):
    auc = roc_auc_score(y, p) if len(np.unique(y)) > 1 else float("nan")
    brier = brier_score_loss(y, p)
    prec, rec, n_push = precision_recall_at_push(y, p, push_th)
    print(f"  [{name:14s}] AUC={auc:.4f}  Brier={brier:.4f}  "
          f"precision@PUSH={prec:.3f} recall@PUSH={rec:.3f} (n_push={n_push})")
    return {"auc": auc, "brier": brier, "precision": prec, "recall": rec, "n_push": n_push}


# ---------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------
def fit_logreg(Xtr, ytr):
    base = Pipeline([
        ("scaler", StandardScaler()),
        ("clf", LogisticRegression(max_iter=2000, class_weight="balanced")),
    ])
    # isotonic calibration (SPEC mục 5)
    model = CalibratedClassifierCV(base, method="isotonic", cv=3)
    model.fit(Xtr, ytr)
    return model


def fit_lightgbm(Xtr, ytr):
    try:
        from lightgbm import LGBMClassifier
    except Exception:
        return None
    # monotonic: tăng -> score không giảm (SPEC mục 5)
    mono_up = {
        "product_ctr", "finish_rate", "engagement_rate",
        "log_best_video_vv", "log_top3_mean_vv", "breakout_count",
        "vv_vs_channel_baseline", "ctr_vs_channel_baseline",
        "vv_growth", "impressions_growth", "clicks_growth",
        "orders_per_1k_impr_lag", "ctor_lag", "log_total_impressions",
    }
    constraints = [1 if f in mono_up else 0 for f in F.MODEL_FEATURES]
    base = LGBMClassifier(
        n_estimators=300, learning_rate=0.05, num_leaves=31,
        min_child_samples=30, subsample=0.8, colsample_bytree=0.8,
        monotone_constraints=constraints, class_weight="balanced", verbose=-1,
    )
    model = CalibratedClassifierCV(base, method="isotonic", cv=3)
    model.fit(Xtr, ytr)
    return model


# ---------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-ship", action="store_true")
    ap.add_argument("--suggest-thresholds", action="store_true")
    args = ap.parse_args()

    cfg = load_config()
    print(f"Loading data from DB ...")
    df = load_data()
    if df.empty:
        print("DB rỗng — không có dữ liệu để train.")
        return
    dates = sorted(df["report_date"].unique())
    print(f"  rows={len(df)}  dates={dates[0]}..{dates[-1]} ({len(dates)} ngày)")

    if args.suggest_thresholds:
        _suggest_thresholds(df, cfg)
        return

    print("Building point-in-time training frame (leak-free) ...")
    train_df = F.build_training_frame(df, cfg)
    if train_df.empty:
        print("Không đủ dữ liệu (cần >= horizon ngày sau mốc T). Dừng.")
        return
    F.assert_no_leakage(F.MODEL_FEATURES)  # chốt chặn rò rỉ

    print(f"  samples={len(train_df)}  positives={int(train_df.y.sum())} "
          f"({train_df.y.mean()*100:.1f}%)  as_of dates={train_df.as_of.nunique()}")

    # --- Split THEO THỜI GIAN ---
    aods = sorted(train_df["as_of"].unique())
    if len(aods) < 2:
        print("Chỉ có 1 mốc as_of -> không thể split out-of-time. Train trên toàn bộ, "
              "bỏ qua đánh giá.")
        cut_idx = len(aods)
    else:
        cut_idx = max(1, int(round(len(aods) * 0.6)))
    cutoff = aods[cut_idx - 1]
    tr = train_df[train_df["as_of"] <= cutoff]
    va = train_df[train_df["as_of"] > cutoff]
    print(f"  TIME-SPLIT: train as_of<={cutoff} (n={len(tr)}), "
          f"valid as_of>{cutoff} (n={len(va)})")

    Xtr = F.build_model_matrix(tr).values
    ytr = tr["y"].values.astype(int)
    push_th = float(cfg["PUSH_TH"])

    print("\nTraining models ...")
    logreg = fit_logreg(Xtr, ytr)
    lgbm = fit_lightgbm(Xtr, ytr)
    print(f"  LogReg: OK ;  LightGBM: {'OK' if lgbm else 'SKIP (chưa cài lightgbm)'}")

    ship_model, ship_name = logreg, "logreg"
    if len(va) > 0 and va["y"].nunique() > 1:
        Xva = F.build_model_matrix(va).values
        yva = va["y"].values.astype(int)
        print("\nOUT-OF-TIME metrics:")
        p_lr = logreg.predict_proba(Xva)[:, 1]
        m_lr = evaluate("LogReg", yva, p_lr, push_th)
        # Sweep ngưỡng PUSH để chọn theo cost (SPEC mục 9)
        print("  PUSH_TH sweep (LogReg):  th | precision | recall | n_push")
        for th in [0.15, 0.20, 0.25, 0.30, 0.40, 0.50, 0.60]:
            pr, rc, n = precision_recall_at_push(yva, p_lr, th)
            print(f"     {th:.2f}    {pr:.3f}      {rc:.3f}    {n}")
        if lgbm is not None:
            m_gb = evaluate("LightGBM", yva, lgbm.predict_proba(Xva)[:, 1], push_th)
            # Ship gate (mục 5): LGBM phải thắng CẢ BA
            wins_all = (
                (m_gb["auc"] >= m_lr["auc"]) and
                (m_gb["brier"] <= m_lr["brier"]) and
                (not np.isnan(m_gb["precision"]) and
                 (np.isnan(m_lr["precision"]) or m_gb["precision"] >= m_lr["precision"]))
            )
            if wins_all:
                ship_model, ship_name = lgbm, "lightgbm"
                print("  -> LightGBM THẮNG cả 3 metric -> ship LightGBM.")
            else:
                print("  -> LightGBM KHÔNG thắng đủ 3 -> giữ LogReg.")
    else:
        print("\n(Valid set quá nhỏ/đơn nhãn -> bỏ qua so sánh, ship LogReg.)")

    # Refit model được chọn trên TOÀN BỘ dữ liệu trước khi ship
    print(f"\nRefit '{ship_name}' trên toàn bộ dữ liệu để ship ...")
    Xall = F.build_model_matrix(train_df).values
    yall = train_df["y"].values.astype(int)
    final_model = fit_lightgbm(Xall, yall) if ship_name == "lightgbm" else fit_logreg(Xall, yall)

    if args.no_ship:
        print("--no-ship -> KHÔNG ghi model.")
        return
    joblib.dump(final_model, V2_PATH)
    print(f"Đã ship model leak-free '{ship_name}' -> {V2_PATH}")
    print("prediction_service sẽ tự ưu tiên dùng model v2 này.")


def _suggest_thresholds(df, cfg):
    """In percentile các đặc trưng phễu trên cụm mới nhất để hiệu chỉnh config."""
    T = sorted(df["report_date"].unique())[-1]
    cl = F.compute_cluster_frame(df, T, cfg)
    print(f"\nPercentile gợi ý (cụm tại {T}, n={len(cl)}):")
    qs = [50, 75, 90, 95, 99]
    for col in ["exposure", "best_video_vv", "total_vv", "product_ctr",
                "finish_rate", "ctor_lag", "video_count"]:
        if col in cl:
            vals = pd.to_numeric(cl[col], errors="coerce").dropna()
            ps = {q: round(float(np.percentile(vals, q)), 4) for q in qs}
            print(f"  {col:16s} {ps}")
    print("\n-> Cập nhật BREAKOUT_VV/VV_MIN/CTR_MIN/... trong decision_config.yaml theo các mức này.")


if __name__ == "__main__":
    main()
