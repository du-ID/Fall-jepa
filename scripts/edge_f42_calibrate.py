"""F42 风险阈值标定工具。

用 Edge 生产推理链（StreamPredictor + RiskEngine）对视频逐帧推理，输出风险分布与 CRITICAL 触发情况，
便于现场用真实摄像头素材重新标定阈值。

用法（仓库根目录）：
    edge/.venv/Scripts/python.exe scripts/edge_f42_calibrate.py <视频> [<视频目录> ...]
    edge/.venv/Scripts/python.exe scripts/edge_f42_calibrate.py "Fall-JEPA-designed for ICT-v1.0-powered by V4.1" \
        --critical 0.80 --hold-seconds 0.3 --out reports/edge-f42-calibration.json
"""
import argparse
import glob
import json
import os
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2  # noqa: E402

from edge.config import RiskConfig  # noqa: E402
from edge.risk import RiskEngine  # noqa: E402
from edge.runtime import StreamPredictor, resolve_model_dir  # noqa: E402


def pct(xs, q):
    if not xs:
        return 0.0
    s = sorted(xs)
    k = (len(s) - 1) * q
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def collect(path, cfg):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    predictor = StreamPredictor(resolve_model_dir())
    engine = RiskEngine(cfg)
    raws, smooths, levels, peaks = [], [], [], []
    crit, first_crit, idx = 0, 0.0, 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        ts = idx / fps
        p = predictor.push(frame, ts)
        if p is not None:
            u = engine.push(p.risk, p.timestamp_seconds)
            raws.append(p.risk)
            smooths.append(u.score)
            levels.append(u.level)
            if u.critical_entered:
                crit += 1
            if u.level == "CRITICAL" and first_crit == 0:
                first_crit = ts
            peaks.append((round(ts, 2), round(p.risk, 3), round(u.score, 3), u.level))
        idx += 1
    cap.release()
    lv = {"SAFE": 0, "WARNING": 0, "CRITICAL": 0}
    for l in levels:
        lv[l] += 1
    n = max(1, len(levels))
    top = sorted(peaks, key=lambda x: x[1], reverse=True)[:6]
    return {
        "duration_s": round(idx / fps, 2), "clips": len(raws),
        "raw_max": round(max(raws), 3) if raws else 0,
        "raw_p95": round(pct(raws, .95), 3), "raw_mean": round(st.mean(raws), 3) if raws else 0,
        "smooth_max": round(max(smooths), 3) if smooths else 0,
        "crit_entered": crit, "first_critical_s": round(first_crit, 2),
        "level_pct": {k: round(100 * v / n, 1) for k, v in lv.items()},
        "top_peaks": [{"t": t, "raw": r, "smooth": s, "lvl": l} for (t, r, s, l) in top],
    }


def expand(paths):
    files = []
    for p in paths:
        if os.path.isdir(p):
            files += sorted(glob.glob(os.path.join(p, "*.mp4")) + glob.glob(os.path.join(p, "*.avi")))
        else:
            files.append(p)
    return files


def main():
    ap = argparse.ArgumentParser(description="F42 风险阈值标定")
    ap.add_argument("videos", nargs="+", help="视频文件或目录")
    ap.add_argument("--warning", type=float, default=.60)
    ap.add_argument("--critical", type=float, default=.85)
    ap.add_argument("--smoothing", type=float, default=.55)
    ap.add_argument("--hold-seconds", type=float, default=.5)
    ap.add_argument("--recovery-seconds", type=float, default=2.0)
    ap.add_argument("--out", default="reports/edge-f42-calibration.json")
    args = ap.parse_args()
    cfg = RiskConfig(args.warning, args.critical, args.smoothing, args.hold_seconds, args.recovery_seconds)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    results = {}
    for path in expand(args.videos):
        name = os.path.basename(path)
        results[name] = collect(path, cfg)
        print("###", name, json.dumps(results[name], ensure_ascii=False), flush=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=2)
    print("WROTE", args.out, flush=True)


if __name__ == "__main__":
    main()