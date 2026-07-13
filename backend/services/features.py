"""Feature engineering cho hệ thống chấm điểm video (SPEC mục 3 + 4).

Nguyên tắc:
- Mọi feature tính từ CỬA SỔ QUAN SÁT (dữ liệu report_date <= T). Không dùng
  số liệu của cửa sổ target (T+1..T+H).
- Đơn vị quyết định: (shop, product_id). Quy creative: (creator, product_id).
- VV / video_items_sold trong dữ liệu là SỐ LIỆU THEO NGÀY (windowed), KHÔNG
  cộng dồn. Vì vậy:
    * "best_video_vv" = max VV của video trên toàn cửa sổ quan sát (đỉnh).
    * "sold_in_window" = TỔNG video_items_sold trên cửa sổ quan sát.
- Đặc trưng phân phối (đỉnh) sửa lỗi thiên vị kênh nhỏ; đặc trưng tương đối
  theo baseline kênh sửa lỗi "nhỏ != dở".
- Cột bán hàng của CỬA SỔ HIỆN TẠI tuyệt đối không vào vector feature của model
  (mục 3.9). Chỉ dùng dạng LỊCH SỬ TRỄ (hậu tố *_lag).
"""

import re
import numpy as np
import pandas as pd

# =====================================================================
# Kiểm soát rò rỉ (SPEC 3.9 + 4)
# =====================================================================
# Các trường bán hàng của CỬA SỔ HIỆN TẠI — cấm xuất hiện trong vector feature
# của model. (Rule quyết định vẫn được dùng số bán hiện tại; ràng buộc này chỉ
# áp cho FEATURE VECTOR đưa vào model.)
LEAKY_FIELDS = [
    "orders",
    "sold", "sold_in_window", "sold_per_video", "sold_growth",
    "video_items_sold", "video_sku_orders",
    "attributed_sku_orders", "Attributed/indirect SKU orders",
    "gmv_video", "shoppable_video_attributed_gmv", "gpm",
    "click_to_order_rate", "ctor", "ctor_sku_rate",
    "best_video_orders",
    # V-to-L hiện ≈ 0 toàn bộ -> không dùng
    "v_to_l_rate", "v_to_l_clicks",
]

# Vector feature LEAK-FREE dùng cho model đi tiếp (mục 3 + 4).
# Lưu ý: *_lag là số bán/chuyển đổi của CỬA SỔ TRƯỚC mốc T (trễ) -> hợp lệ.
MODEL_FEATURES = [
    # 3.2 tỉ lệ (tự tính từ count thô)
    "product_ctr", "finish_rate",
    "like_rate", "share_rate", "comment_rate", "engagement_rate",
    "new_follower_rate",
    # 3.3 đỉnh phân phối (log1p cho count đuôi nặng)
    "log_best_video_vv", "log_top3_mean_vv", "breakout_count", "vv_concentration",
    # 3.4 tương đối theo baseline kênh
    "vv_vs_channel_baseline", "ctr_vs_channel_baseline",
    # 3.5 tốc độ
    "vv_growth", "impressions_growth", "clicks_growth",
    # 3.6 chuyển đổi theo exposure — LAGGED
    "orders_per_1k_impr_lag", "ctor_lag",
    # 3.7 trưởng thành / stage
    "log_video_count", "days_active", "log_total_impressions",
]

# Feature PHẢN ÁNH HIỆU SUẤT -> tính lại trên bản đã trừ ngày bùng (khi đã nguội).
# KHÔNG gồm log_video_count / days_active: tuổi & số video là sự thật về sản phẩm,
# không xoá theo ngày bùng.
SCORE_ADJUST_FEATURES = [
    "product_ctr", "finish_rate",
    "like_rate", "share_rate", "comment_rate", "engagement_rate", "new_follower_rate",
    "log_best_video_vv", "log_top3_mean_vv", "breakout_count", "vv_concentration",
    "vv_vs_channel_baseline", "ctr_vs_channel_baseline",
    "vv_growth", "impressions_growth", "clicks_growth",
    "orders_per_1k_impr_lag", "ctor_lag",
    "log_total_impressions",
]


def assert_no_leakage(feature_cols):
    """Raise nếu vector feature chứa bất kỳ trường bán hàng cửa sổ hiện tại.

    Dùng bởi test tự động (SPEC acceptance #2).
    """
    leaks = sorted(set(feature_cols) & set(LEAKY_FIELDS))
    if leaks:
        raise AssertionError(
            f"Feature vector chứa trường rò rỉ (sales cửa sổ hiện tại): {leaks}"
        )
    return True


# =====================================================================
# Helper cơ bản
# =====================================================================
_PRODUCT_ID_RE = re.compile(r"\((\d+)\)")


def extract_product_id(product_str):
    """Tách product_id trong ngoặc cuối tên Products: '...Top(1732...)' -> '1732...'.

    Trả None nếu không khớp.
    """
    if product_str is None or (isinstance(product_str, float) and np.isnan(product_str)):
        return None
    m = _PRODUCT_ID_RE.findall(str(product_str))
    return m[-1] if m else None


def safe_div(num, den):
    """Chia an toàn: mẫu = 0 / NaN -> 0 (không để NaN/inf)."""
    num = np.asarray(num, dtype="float64")
    den = np.asarray(den, dtype="float64")
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where((den == 0) | ~np.isfinite(den), 0.0, num / den)
    out = np.where(np.isfinite(out), out, 0.0)
    return out if out.shape else float(out)


def _col(df, name, default=0.0):
    """Lấy cột nếu có, ngược lại trả Series default (an toàn với dữ liệu cũ)."""
    if name in df.columns:
        return pd.to_numeric(df[name], errors="coerce")
    return pd.Series(default, index=df.index, dtype="float64")


def _has_signal(series):
    """Cột có dữ liệu thật không (không toàn null/0)."""
    s = pd.to_numeric(series, errors="coerce")
    return bool(s.notna().any() and (s.fillna(0) != 0).any())


# =====================================================================
# Velocity (3.5) — tính trên chuỗi snapshot theo ngày
# =====================================================================
def add_velocity(df):
    """Thêm vv_growth / impressions_growth / clicks_growth cho từng dòng snapshot.

    growth = (giá trị hôm nay - trung bình rolling gần đây) / trung bình rolling.
    VV theo ngày (windowed) nên dùng trực tiếp, không diff cộng dồn.
    """
    df = df.sort_values(["video_id", "report_date"]).copy()

    def _growth(col_in, col_out):
        vals = _col(df, col_in)
        df[col_in + "__num"] = vals.values
        grouped = df.groupby("video_id", sort=False)[col_in + "__num"]
        previous = pd.concat(
            [grouped.shift(offset) for offset in (1, 2, 3)],
            axis=1,
        )
        roll = previous.mean(axis=1, skipna=True)
        base = roll.replace(0, np.nan)
        df[col_out] = ((df[col_in + "__num"] - roll) / base).fillna(0.0)
        df.drop(columns=[col_in + "__num"], inplace=True)

    _growth("vv", "vv_growth")
    _growth("product_impressions", "impressions_growth")
    _growth("product_clicks", "clicks_growth")
    df.replace([np.inf, -np.inf], 0.0, inplace=True)
    return df


# =====================================================================
# Baseline theo kênh (3.4)
# =====================================================================
def channel_baselines(df, as_of_date, config):
    """median VV & CTR theo từng creator trong cửa sổ rolling TRƯỚC mốc T.

    Trả dict creator_id -> {'vv': median, 'ctr': median, 'days': n_days}.
    Cold-start xử lý ở chỗ gọi (so cohort) khi days < MIN_DAYS_FOR_BASELINE.
    """
    win = int(config.get("BASELINE_WINDOW_DAYS", 14))
    as_of = pd.to_datetime(as_of_date)
    lo = as_of - pd.Timedelta(days=win)
    rd = pd.to_datetime(df["report_date"])
    hist = df[(rd < as_of) & (rd >= lo)]
    out = {}
    if hist.empty:
        return out
    key = "creator_id" if "creator_id" in hist.columns else "creator_name"
    for cid, g in hist.groupby(key):
        out[cid] = {
            "vv": float(np.nanmedian(_col(g, "vv"))) if len(g) else 0.0,
            "ctr": float(np.nanmedian(_col(g, "click_through_rate"))) if len(g) else 0.0,
            "days": int(pd.to_datetime(g["report_date"]).dt.date.nunique()),
        }
    return out


# =====================================================================
# Feature số của 1 cụm trên 1 LÁT dữ liệu (dùng cho cả lifetime & bản đã trừ
# ngày bùng). Tách riêng để tính lại được mà không lặp code.
# =====================================================================
def _slice_features(g, ctx):
    """Tính toàn bộ feature số (rule + model + display-numeric) từ lát `g`.

    `ctx` mang các giá trị dùng chung toàn frame: breakout_vv, has_impr,
    has_clicks, baselines, lag_date, cohort_vv, cohort_ctr, min_days_base,
    as_of, config.
    """
    breakout_vv = ctx["breakout_vv"]
    has_impr = ctx["has_impr"]
    has_clicks = ctx["has_clicks"]
    baselines = ctx["baselines"]
    lag_date = ctx["lag_date"]
    cohort_vv = ctx["cohort_vv"]
    cohort_ctr = ctx["cohort_ctr"]
    min_days_base = ctx["min_days_base"]
    as_of = ctx["as_of"]
    config = ctx["config"]

    # ---- per-video over slice ----
    vstat = g.groupby("video_id").agg(
        peak_vv=("vv", "max"),
        sold_window=("video_items_sold", "sum"),
        orders_window=("orders", "sum") if "orders" in g.columns else ("video_items_sold", "sum"),
        last_growth=("vv_growth", "last"),
    )
    peak = vstat["peak_vv"].fillna(0)
    peak_sorted = peak.sort_values(ascending=False)
    best_video_vv = float(peak_sorted.iloc[0]) if len(peak_sorted) else 0.0
    top3_mean_vv = float(peak_sorted.head(3).mean()) if len(peak_sorted) else 0.0
    total_vv_peak = float(peak.sum())
    breakout_count = int((peak >= breakout_vv).sum())
    vv_concentration = float(safe_div(best_video_vv, total_vv_peak))
    video_count = int(vstat.shape[0])

    best_vid = peak_sorted.index[0] if len(peak_sorted) else None
    best_video_orders = int(vstat.loc[best_vid, "orders_window"]) if best_vid is not None else 0
    sold_in_window = int(vstat["sold_window"].sum())

    # ---- pass_videos (SPEC 6.1.2): có đơn HOẶC growth>0.2 HOẶC breakout ----
    pass_mask = (
        (vstat["sold_window"] > 0)
        | (vstat["last_growth"] > 0.2)
        | (vstat["peak_vv"] >= breakout_vv)
    )
    pass_videos = int(pass_mask.sum())

    # ---- exposure (impressions thật, fallback VV) ----
    if has_impr:
        total_impressions = float(_col(g, "product_impressions").sum())
    else:
        total_impressions = total_vv_peak
    exposure = total_impressions

    # ---- ratio features (3.2) ----
    sum_vv = float(_col(g, "vv").sum())
    if has_impr and has_clicks:
        product_ctr = float(safe_div(_col(g, "product_clicks").sum(),
                                     _col(g, "product_impressions").sum()))
    else:
        product_ctr = float(np.nanmean(_col(g, "click_through_rate"))) if len(g) else 0.0
    finish_rate = float(np.nanmean(_col(g, "video_finish_rate"))) if len(g) else 0.0
    like_rate = float(safe_div(_col(g, "likes").sum(), sum_vv))
    share_rate = float(safe_div(_col(g, "shares").sum(), sum_vv))
    comment_rate = float(safe_div(_col(g, "comments").sum(), sum_vv))
    engagement_rate = float(safe_div(
        _col(g, "likes").sum() + _col(g, "comments").sum() + _col(g, "shares").sum(),
        sum_vv))
    new_follower_rate = float(safe_div(_col(g, "new_followers").sum(), sum_vv))

    # ---- lagged conversion (3.6) ----
    if lag_date is not None:
        gl = g[g["report_date"] <= lag_date]
        clicks_lag = float(_col(gl, "product_clicks").sum())
        impr_lag = float(_col(gl, "product_impressions").sum())
        sold_lag = float(_col(gl, "video_items_sold").sum())
        ctor_lag = float(safe_div(sold_lag, clicks_lag)) if has_clicks else \
            float(np.nanmean(_col(gl, "click_to_order_rate"))) if len(gl) else 0.0
        orders_per_1k_impr_lag = float(safe_div(sold_lag, impr_lag / 1000.0)) if has_impr else 0.0
    else:
        ctor_lag = 0.0
        orders_per_1k_impr_lag = 0.0

    # ---- relative-to-channel baseline (3.4) + cold-start cohort ----
    cid = g["creator_id"].iloc[0] if "creator_id" in g.columns and g["creator_id"].notna().any() else None
    b = baselines.get(cid)
    if b and b["days"] >= min_days_base and b["vv"] > 0:
        base_vv, base_ctr = b["vv"], (b["ctr"] or cohort_ctr)
    else:
        base_vv, base_ctr = cohort_vv, cohort_ctr
    vv_vs_channel_baseline = float(safe_div(best_video_vv, max(base_vv, 1.0)))
    ctr_vs_channel_baseline = float(safe_div(product_ctr, base_ctr)) if base_ctr else 0.0

    # ---- velocity (cụm) ----
    vv_growth = float(vstat["last_growth"].mean()) if len(vstat) else 0.0
    impressions_growth = float(np.nanmean(_col(g, "impressions_growth"))) if "impressions_growth" in g else 0.0
    clicks_growth = float(np.nanmean(_col(g, "clicks_growth"))) if "clicks_growth" in g else 0.0

    # ---- maturity / stage (3.7) ----
    post_dates = pd.to_datetime(g.get("time"), errors="coerce").dt.date.dropna()
    first_post = post_dates.min() if len(post_dates) else g["report_date"].min()
    days_active = int((as_of - first_post).days) if first_post else 0
    last_post = post_dates.max() if len(post_dates) else g["report_date"].max()
    days_since_last_upload = int((as_of - last_post).days) if last_post else 0
    stage = _stage(days_active, exposure, config)

    return {
        # rule (mục 6) + display-numeric
        "exposure": exposure, "video_count": video_count, "days_active": days_active,
        "sold_in_window": sold_in_window, "pass_videos": pass_videos,
        "best_video_vv": best_video_vv, "best_video_orders": best_video_orders,
        "top3_mean_vv": top3_mean_vv, "breakout_count": breakout_count,
        "vv_concentration": vv_concentration, "total_vv": total_vv_peak,
        "product_ctr": product_ctr, "ctor_lag": ctor_lag, "finish_rate": finish_rate,
        "stage": stage, "total_impressions": total_impressions,
        "avg_vv": float(safe_div(total_vv_peak, video_count)),
        "days_since_last_upload": days_since_last_upload,
        # model features (leak-free)
        "like_rate": like_rate, "share_rate": share_rate, "comment_rate": comment_rate,
        "engagement_rate": engagement_rate, "new_follower_rate": new_follower_rate,
        "log_best_video_vv": float(np.log1p(best_video_vv)),
        "log_top3_mean_vv": float(np.log1p(top3_mean_vv)),
        "vv_vs_channel_baseline": vv_vs_channel_baseline,
        "ctr_vs_channel_baseline": ctr_vs_channel_baseline,
        "vv_growth": vv_growth, "impressions_growth": impressions_growth,
        "clicks_growth": clicks_growth,
        "orders_per_1k_impr_lag": orders_per_1k_impr_lag,
        "log_video_count": float(np.log1p(video_count)),
        "log_total_impressions": float(np.log1p(total_impressions)),
    }


def _mark_old_spike_rows(df, ctx, sa):
    """Mark stale spike rows once for the full frame instead of per product/video."""
    keys = ["user_name", "shop_name", "video_id"]
    daily = df.assign(_spike_vv=_col(df, "vv").fillna(0)).groupby(
        keys + ["report_date"], dropna=False, sort=False
    )["_spike_vv"].sum().reset_index()
    positive = daily[daily["_spike_vv"] > 0]
    if positive.empty:
        df["_drop_old_spike"] = False
        return df

    baselines = positive.groupby(keys, dropna=False, sort=False)["_spike_vv"].median().rename("_spike_base")
    daily = daily.merge(baselines, on=keys, how="left")
    min_base = float(sa.get("MIN_BASELINE_VV", 50))
    spike_mult = float(sa.get("SPIKE_MULT", 4.0))
    threshold = np.maximum(
        float(ctx["breakout_vv"]),
        spike_mult * daily["_spike_base"].fillna(0).clip(lower=min_base),
    )
    daily["_is_spike"] = daily["_spike_vv"] >= threshold
    recent_spike_keys = pd.MultiIndex.from_frame(
        daily.loc[
            daily["_is_spike"] & (daily["report_date"] > ctx["recent_lo"]),
            keys,
        ].drop_duplicates()
    )
    daily_keys = pd.MultiIndex.from_frame(daily[keys])
    daily["_drop_old_spike"] = (
        daily["_is_spike"]
        & (daily["report_date"] <= ctx["recent_lo"])
        & ~daily_keys.isin(recent_spike_keys)
    )
    drop_keys = pd.MultiIndex.from_frame(
        daily.loc[daily["_drop_old_spike"], keys + ["report_date"]]
    )
    row_keys = pd.MultiIndex.from_frame(df[keys + ["report_date"]])
    df["_drop_old_spike"] = row_keys.isin(drop_keys)
    return df


def _spike_adjusted_slice(g, ctx, sa):
    """Trả lát `g` đã BỎ các ngày bùng CŨ của những video đã nguội.

    Phát hiện theo từng video: ngày bùng = VV ngày >= max(BREAKOUT_VV,
    SPIKE_MULT × trung vị VV ngày của chính video). Nếu video còn bùng trong
    cửa sổ gần đây -> giữ nguyên. Nếu mọi ngày bùng đều cũ -> bỏ các ngày đó.
    Không có gì để bỏ -> trả lại chính `g` (so sánh `is`).
    """
    recent_lo = ctx["recent_lo"]
    breakout_vv = ctx["breakout_vv"]
    spike_mult = float(sa.get("SPIKE_MULT", 4.0))
    min_base = float(sa.get("MIN_BASELINE_VV", 50))

    if "_drop_old_spike" in g.columns:
        drop = g["_drop_old_spike"].fillna(False).astype(bool)
        if not drop.any():
            return g
        return g[~drop]

    drop = pd.Series(False, index=g.index)
    for vid, gv in g.groupby("video_id"):
        vv = _col(gv, "vv")
        daily = vv.groupby(gv["report_date"]).sum()
        pos = daily[daily > 0]
        if pos.empty:
            continue
        base = max(float(pos.median()), min_base)
        th = max(breakout_vv, spike_mult * base)
        spike_days = list(daily[daily >= th].index)
        if not spike_days:
            continue
        # còn bùng gần đây -> giữ nguyên video này (đang chạy tốt thật)
        if any(d > recent_lo for d in spike_days):
            continue
        stale = [d for d in spike_days if d <= recent_lo]
        if stale:
            drop |= (g["video_id"] == vid) & (g["report_date"].isin(stale))

    if not drop.any():
        return g
    return g[~drop]


# =====================================================================
# Tổng hợp cụm (shop, product_id) "as of T"
# =====================================================================
def compute_cluster_frame(df, as_of_date, config):
    """Trả DataFrame 1 dòng / cụm quyết định (user, shop, product_id) tại mốc T.

    Gồm: input cho rule (mục 6) + MODEL_FEATURES (leak-free) + cột hiển thị.
    An toàn với dữ liệu cũ (product_impressions/clicks/... NULL) bằng fallback.
    """
    df = df.copy()
    df["report_date"] = pd.to_datetime(df["report_date"]).dt.date
    as_of = pd.to_datetime(as_of_date).date()

    # Cửa sổ quan sát: report_date <= T
    obs = df[df["report_date"] <= as_of].copy()
    if obs.empty:
        return pd.DataFrame()

    # product_id (tách từ tên, fallback chính tên product)
    if "product_id" not in obs.columns or obs["product_id"].isna().all():
        obs["product_id"] = obs["product"].apply(extract_product_id)
    obs["product_id"] = obs["product_id"].fillna(obs["product"].astype(str))

    obs = add_velocity(obs)

    has_impr = _has_signal(obs.get("product_impressions", pd.Series(dtype=float)))
    has_clicks = _has_signal(obs.get("product_clicks", pd.Series(dtype=float)))

    # Mốc lag = ngày snapshot gần nhất TRƯỚC T (cho ctor_lag / orders_per_1k_impr_lag)
    prior_dates = sorted([d for d in obs["report_date"].unique() if d < as_of])
    lag_date = prior_dates[-1] if prior_dates else None

    # Cửa sổ "gần đây" để đo độ tươi (freshness gate)
    recent_window = int(config.get("RECENT_WINDOW_DAYS", 3))
    recent_lo = (pd.Timestamp(as_of) - pd.Timedelta(days=recent_window)).date()

    baselines = channel_baselines(df, as_of_date, config)
    cohort_vv = float(np.nanmedian(_col(obs, "vv"))) or 1.0
    cohort_ctr = float(np.nanmedian(_col(obs, "click_through_rate"))) or 0.0
    min_days_base = int(config.get("MIN_DAYS_FOR_BASELINE", 14))
    breakout_vv = float(config.get("BREAKOUT_VV", 3000))

    # Bối cảnh dùng chung cho mọi cụm (truyền vào _slice_features).
    ctx = {
        "breakout_vv": breakout_vv, "has_impr": has_impr, "has_clicks": has_clicks,
        "baselines": baselines, "lag_date": lag_date,
        "cohort_vv": cohort_vv, "cohort_ctr": cohort_ctr,
        "min_days_base": min_days_base, "as_of": as_of, "config": config,
        "recent_lo": recent_lo,
    }
    sa = config.get("SPIKE_ADJUST", {}) or {}
    sa_enabled = bool(sa.get("ENABLED", False))
    min_score_rows = int(sa.get("MIN_SCORE_ROWS", 2))
    if sa_enabled:
        obs = _mark_old_spike_rows(obs, ctx, sa)

    grain = ["user_name", "shop_name", "product_id"]
    rows = []
    for keys, g in obs.groupby(grain, dropna=False):
        user_name, shop_name, product_id = keys

        # Feature lifetime (cho cột hiển thị + rule + freshness).
        feat = _slice_features(g, ctx)

        # Điều chỉnh điểm: nếu đã nguội, tính lại FEATURE MODEL trên bản đã trừ
        # ngày bùng cũ -> score phản ánh hiệu suất hiện tại. Cột hiển thị giữ lifetime.
        spike_adjusted = False
        if sa_enabled:
            g_score = _spike_adjusted_slice(g, ctx, sa)
            if g_score is not g and len(g_score) >= min_score_rows:
                adj = _slice_features(g_score, ctx)
                for k in SCORE_ADJUST_FEATURES:
                    feat[k] = adj[k]
                spike_adjusted = True

        # ---- hoạt động GẦN ĐÂY (freshness gate) — luôn theo lifetime ----
        g_recent = g[g["report_date"] > recent_lo]
        rv = _col(g_recent, "vv")
        recent_vv = float(rv.sum()) if len(rv) else 0.0
        recent_best_vv = float(rv.max()) if len(rv) and rv.notna().any() else 0.0
        if not np.isfinite(recent_best_vv):
            recent_best_vv = 0.0
        recent_sold = float(_col(g_recent, "video_items_sold").sum()) if len(g_recent) else 0.0
        # giai đoạn TRƯỚC cửa sổ gần đây — để phân biệt "bùng phát trở lại" với "vẫn đều"
        g_prior = g[g["report_date"] <= recent_lo]
        pv = _col(g_prior, "vv")
        prior_best_vv = float(pv.max()) if len(pv) and pv.notna().any() else 0.0
        if not np.isfinite(prior_best_vv):
            prior_best_vv = 0.0
        prior_sold = float(_col(g_prior, "video_items_sold").sum()) if len(g_prior) else 0.0

        # ---- display / identity ----
        product_name = str(g["product"].mode().iloc[0]) if not g["product"].mode().empty else str(product_id)
        top_creator = (
            g.groupby("creator_name")["vv"].sum().sort_values(ascending=False).index[0]
            if "creator_name" in g.columns and g["creator_name"].notna().any() else "Unknown"
        )
        n_creators = int(g["creator_name"].nunique()) if "creator_name" in g.columns else 1

        rows.append({
            # khoá / hiển thị
            "user_name": user_name, "shop_name": shop_name,
            "product_id": product_id, "product": product_name,
            "creator_name": top_creator, "n_creators": n_creators,
            # feature số (rule + model; model có thể đã trừ ngày bùng)
            **feat,
            # freshness gate
            "recent_vv": recent_vv, "recent_best_vv": recent_best_vv,
            "recent_sold": recent_sold,
            "prior_best_vv": prior_best_vv, "prior_sold": prior_sold,
            # cờ minh bạch: score có dựa trên bản đã trừ ngày bùng không
            "spike_adjusted": spike_adjusted,
        })

    out = pd.DataFrame(rows)
    if not out.empty:
        out = out.replace([np.inf, -np.inf], 0.0)
    return out


def _stage(days_active, exposure, config):
    s = config.get("STAGE", {})
    if days_active <= int(s.get("new_max_days", 7)):
        return "new"
    if days_active >= int(s.get("established_min_days", 14)) and \
       exposure >= float(s.get("established_min_impr", 3000)):
        return "established"
    return "growing"


def build_model_matrix(cluster_df):
    """Lấy ma trận MODEL_FEATURES (leak-free) từ cluster_df, NaN/inf -> 0."""
    assert_no_leakage(MODEL_FEATURES)
    X = cluster_df.reindex(columns=MODEL_FEATURES, fill_value=0.0)
    return X.replace([np.inf, -np.inf], 0.0).fillna(0.0)


# =====================================================================
# Nhãn point-in-time (SPEC mục 4) — cho train_eval
# =====================================================================
def make_label(df, as_of_date, config):
    """y theo (user, shop, product_id): bán thêm >= min_items trong T+1..T+H.

    Trả dict {(user, shop, product_id): 0/1} dựa trên TỔNG video_items_sold của
    các snapshot trong cửa sổ target (CHỈ để gán nhãn, không vào feature).
    """
    tgt = config.get("TARGET", {})
    horizon = int(tgt.get("horizon_days", 7))
    min_items = int(tgt.get("min_items", 2))

    df = df.copy()
    df["report_date"] = pd.to_datetime(df["report_date"]).dt.date
    as_of = pd.to_datetime(as_of_date).date()
    hi = as_of + pd.Timedelta(days=horizon)

    fut = df[(df["report_date"] > as_of) & (df["report_date"] <= hi)].copy()
    if fut.empty:
        return {}
    if "product_id" not in fut.columns or fut["product_id"].isna().all():
        fut["product_id"] = fut["product"].apply(extract_product_id)
    fut["product_id"] = fut["product_id"].fillna(fut["product"].astype(str))

    sold = fut.groupby(["user_name", "shop_name", "product_id"])["video_items_sold"].sum()
    return {k: int(v >= min_items) for k, v in sold.items()}


def build_training_frame(df, config, as_of_dates=None, min_target_days=None):
    """Ghép feature 'as of T' + nhãn cho NHIỀU mốc T (point-in-time).

    Chỉ giữ mốc T còn đủ ngày target phía sau (tránh nhãn cụt). Trả DataFrame
    gồm MODEL_FEATURES + cột 'y' + khoá + 'as_of'.
    """
    df = df.copy()
    df["report_date"] = pd.to_datetime(df["report_date"]).dt.date
    horizon = int(config.get("TARGET", {}).get("horizon_days", 7))
    if min_target_days is None:
        min_target_days = horizon
    all_dates = sorted(df["report_date"].unique())
    max_date = all_dates[-1]
    if as_of_dates is None:
        as_of_dates = [d for d in all_dates
                       if (max_date - d).days >= min_target_days]

    frames = []
    for T in as_of_dates:
        feats = compute_cluster_frame(df, T, config)
        if feats.empty:
            continue
        labels = make_label(df, T, config)
        feats["y"] = [
            labels.get((r.user_name, r.shop_name, r.product_id), 0)
            for r in feats.itertuples()
        ]
        feats["as_of"] = T
        frames.append(feats)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)
