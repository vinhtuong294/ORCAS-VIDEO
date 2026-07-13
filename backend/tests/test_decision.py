"""Unit test cho tầng quyết định & chống rò rỉ (SPEC mục 10 — Definition of Done).

Chạy: từ thư mục backend ->  python -m pytest tests/ -q
Hoặc:                        python tests/test_decision.py
"""

import os
import sys
from datetime import date, timedelta

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.config_loader import load_config
from services import features as F
from services.prediction_service import (
    decide, compute_bottleneck_stage,
    DEC_PUSH, DEC_ITER, DEC_STOP, DEC_TEST, DEC_WARN, DEC_PENDING,
)

CFG = load_config()


def base_cluster(**over):
    """Cụm 'đủ phơi nhiễm, phễu ổn' mặc định; override từng field cho mỗi case."""
    c = dict(
        exposure=5000, video_count=4, days_active=20,
        sold_in_window=0, pass_videos=0,
        best_video_vv=2000, best_video_orders=0,
        product_ctr=0.05, ctor_lag=0.05, finish_rate=0.10,
        stage="established",
    )
    c.update(over)
    return c


# ---------------------------------------------------------------------
# Acceptance #2 — vector feature KHÔNG chứa trường bán hàng cửa sổ hiện tại
# ---------------------------------------------------------------------
def test_no_leakage_in_model_features():
    # Không giao nhau với danh sách rò rỉ
    leaks = set(F.MODEL_FEATURES) & set(F.LEAKY_FIELDS)
    assert leaks == set(), f"Feature rò rỉ: {leaks}"
    # Hàm kiểm tra tự động phải pass
    assert F.assert_no_leakage(F.MODEL_FEATURES) is True


def test_leakage_detector_catches_bad_vector():
    bad = list(F.MODEL_FEATURES) + ["video_items_sold"]
    try:
        F.assert_no_leakage(bad)
        assert False, "assert_no_leakage phải raise khi có trường bán hàng"
    except AssertionError as e:
        assert "video_items_sold" in str(e)


# ---------------------------------------------------------------------
# Acceptance #3 — exposure dưới ngưỡng / VV≈0 -> PENDING (low), KHÔNG WARNING/STOP
# ---------------------------------------------------------------------
def test_low_exposure_is_pending_low():
    c = base_cluster(exposure=10, video_count=1, best_video_vv=5, sold_in_window=0)
    dec, conf, bn, reason = decide(c, prob=0.0, cfg=CFG)
    assert dec == DEC_PENDING
    assert conf == "low"
    assert dec not in (DEC_WARN, DEC_STOP)


def test_zero_vv_is_pending_not_warning():
    c = base_cluster(exposure=0, video_count=1, best_video_vv=0,
                     product_ctr=0.0, finish_rate=0.0, ctor_lag=0.0, sold_in_window=0)
    dec, conf, bn, reason = decide(c, prob=0.0, cfg=CFG)
    assert dec == DEC_PENDING
    assert conf == "low"


# ---------------------------------------------------------------------
# Acceptance #4 — kênh nhỏ, avg view thấp nhưng có video breakout
#   KHÔNG bị PENDING; phải ra TEST (MAX VIEW) hoặc PUSH. (case A/B)
# ---------------------------------------------------------------------
def test_breakout_small_channel_no_order_becomes_test():
    # Kênh A: 19 video ~50 view + 1 video 10k view, CHƯA có đơn, đang test.
    # best_video_vv >= BREAKOUT_VV và product_ctr >= CTR_MIN -> breakout=True
    # -> TEST kể cả khi model prob THẤP (đây chính là lỗi cũ được sửa).
    c = base_cluster(
        stage="new", days_active=3, video_count=5,
        best_video_vv=10000, product_ctr=0.05, sold_in_window=0,
        exposure=10500,  # đủ phơi nhiễm để qua B1
    )
    dec, conf, bn, reason = decide(c, prob=0.0, cfg=CFG)
    assert dec == DEC_TEST, f"got {dec}"
    assert dec != DEC_PENDING


def test_breakout_small_channel_with_order_becomes_push():
    # Kênh A sau khi có đơn + model nhận diện breakout (prob cao) -> PUSH.
    c = base_cluster(
        stage="new", days_active=4, video_count=5,
        best_video_vv=10000, best_video_orders=3, product_ctr=0.05,
        sold_in_window=3, pass_videos=2, exposure=10500,
    )
    dec, conf, bn, reason = decide(c, prob=0.40, cfg=CFG)
    assert dec == DEC_PUSH, f"got {dec}"
    assert dec != DEC_PENDING


def test_even_channel_no_breakout_not_better_than_A():
    # Kênh B: đều 600 view/video, không breakout, chưa đơn, đang test, prob thấp
    # -> PENDING (đúng: không có tín hiệu đột phá).
    c = base_cluster(
        stage="new", days_active=3, video_count=5,
        best_video_vv=600, product_ctr=0.005, sold_in_window=0, exposure=3000,
    )
    dec, conf, bn, reason = decide(c, prob=0.0, cfg=CFG)
    assert dec == DEC_PENDING


# ---------------------------------------------------------------------
# Acceptance #5 — mọi ITERATING/WARNING/STOP đều có bottleneck_stage + reason
# ---------------------------------------------------------------------
def test_all_negative_decisions_have_bottleneck_and_reason():
    grid = []
    for prob in [0.0, 0.05, 0.1, 0.3, 0.6]:
        for sold in [0, 1, 5]:
            for vids in [1, 3, 8]:
                for stage in ["new", "growing", "established"]:
                    for bvv in [50, 600, 4000]:
                        for ctr in [0.0, 0.02]:
                            grid.append(base_cluster(
                                exposure=4000, video_count=vids, days_active=20,
                                sold_in_window=sold, pass_videos=min(sold, 1),
                                best_video_vv=bvv, product_ctr=ctr,
                                ctor_lag=0.0 if sold == 0 else 0.02,
                                finish_rate=0.0 if bvv < 600 else 0.05,
                                stage=stage,
                            ))
    checked = 0
    for c in grid:
        dec, conf, bn, reason = decide(c, prob=0.2, cfg=CFG)
        if dec in (DEC_ITER, DEC_WARN, DEC_STOP):
            assert bn in ("content", "product", "offer", "scale"), f"bottleneck rỗng cho {dec}"
            assert reason and reason.strip(), f"reason rỗng cho {dec}"
            checked += 1
    assert checked > 0, "Không sinh ra case ITER/WARN/STOP nào"


def test_bottleneck_order_content_first():
    # best_video_vv thấp -> content trước tiên dù các tầng sau cũng kém
    c = base_cluster(best_video_vv=100, finish_rate=0.0, product_ctr=0.0, ctor_lag=0.0)
    assert compute_bottleneck_stage(c, CFG) == "content"
    # phễu trên ổn, ctr kém -> product
    c = base_cluster(best_video_vv=4000, finish_rate=0.10, product_ctr=0.0, ctor_lag=0.0)
    assert compute_bottleneck_stage(c, CFG) == "product"
    # ctr ổn, ctor kém -> offer
    c = base_cluster(best_video_vv=4000, finish_rate=0.10, product_ctr=0.05, ctor_lag=0.0)
    assert compute_bottleneck_stage(c, CFG) == "offer"
    # tất cả ổn -> scale
    c = base_cluster(best_video_vv=4000, finish_rate=0.10, product_ctr=0.05, ctor_lag=0.05)
    assert compute_bottleneck_stage(c, CFG) == "scale"


# ---------------------------------------------------------------------
# Spike-adjust — score phản ánh hiện tại: trừ ngày viral CŨ khi đã nguội,
# nhưng GIỮ khi đang còn bùng.
# ---------------------------------------------------------------------
_AS_OF = date(2026, 6, 27)


def _mkrow(d, vid, vv, sold=0):
    return dict(
        user_name="U", shop_name="S", creator_name="C", creator_id="c1",
        product="Cool Tee(111)", product_id="111", video_id=vid, time=str(d),
        vv=vv, likes=vv * 0.05, comments=1, shares=1, new_followers=1,
        v_to_l_clicks=0, product_impressions=vv * 1.2, product_clicks=vv * 0.02,
        unique_customers=0, orders=sold, video_items_sold=sold, video_sku_orders=sold,
        click_through_rate=0.02, v_to_l_rate=0, video_finish_rate=0.05,
        click_to_order_rate=0.01, ctor_sku_rate=0, diagnosis="", report_date=d,
    )


def _cooled_spike_df():
    """1 video viral 50k cách đây 40 ngày, sau đó chỉ ~80 view/ngày (đã nguội)."""
    rows = [_mkrow(_AS_OF - timedelta(days=40), "vA", 50000, sold=20)]
    for i in range(1, 35):
        rows.append(_mkrow(_AS_OF - timedelta(days=35 - i), "vA", 80))
    return F.add_velocity(pd.DataFrame(rows))


def _hot_spike_df():
    """Đều ~80 view/ngày, rồi BÙNG 50k HÔM QUA (trong cửa sổ gần đây)."""
    rows = [_mkrow(_AS_OF - timedelta(days=40 - i), "vB", 80) for i in range(40)]
    rows.append(_mkrow(_AS_OF - timedelta(days=1), "vB", 50000, sold=20))
    return F.add_velocity(pd.DataFrame(rows))


def test_spike_adjust_cooled_lowers_model_feature_but_keeps_display():
    out = F.compute_cluster_frame(_cooled_spike_df(), _AS_OF, CFG)
    r = out.iloc[0]
    assert bool(r["spike_adjusted"]) is True, "phải đánh dấu đã trừ ngày viral cũ"
    # cột hiển thị giữ lifetime trung thực
    assert int(r["best_video_vv"]) == 50000
    # feature đưa vào model phải tụt về mức bình thường hiện tại (log1p(80)≈4.39, KHÔNG ≈10.8)
    assert r["log_best_video_vv"] < 6.0, f"feature model vẫn bị viral cũ kéo cao: {r['log_best_video_vv']}"


def test_spike_adjust_keeps_currently_hot():
    out = F.compute_cluster_frame(_hot_spike_df(), _AS_OF, CFG)
    r = out.iloc[0]
    assert bool(r["spike_adjusted"]) is False, "đang còn bùng -> KHÔNG được trừ"
    assert r["log_best_video_vv"] > 10.0, "đang hot -> feature model phải giữ đỉnh cao"


def test_spike_adjust_score_drops_when_cooled():
    df = _cooled_spike_df()
    cfg_off = dict(CFG); cfg_off["SPIKE_ADJUST"] = {"ENABLED": False}
    cfg_on = dict(CFG); cfg_on["SPIKE_ADJUST"] = {
        "ENABLED": True, "SPIKE_MULT": 4.0, "MIN_BASELINE_VV": 50, "MIN_SCORE_ROWS": 2}
    out_off = F.compute_cluster_frame(df, _AS_OF, cfg_off)
    out_on = F.compute_cluster_frame(df, _AS_OF, cfg_on)
    # bản đã trừ phải có feature đỉnh thấp hơn rõ rệt
    assert out_on.iloc[0]["log_best_video_vv"] < out_off.iloc[0]["log_best_video_vv"]


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    passed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS  {fn.__name__}")
            passed += 1
        except Exception as e:
            print(f"FAIL  {fn.__name__}: {e}")
    print(f"\n{passed}/{len(fns)} passed")
