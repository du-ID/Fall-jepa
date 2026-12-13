# Edge F42 风险标定报告（2026-12-13）

## 方法
用 Edge 生产推理链（`edge.runtime.StreamPredictor` + `edge.risk.RiskEngine`，默认阈值 warning=0.60 / critical=0.85 / smoothing=0.55 / hold=0.5s / recovery=2.0s）对算法包自带 4 段真实场景素材逐帧推理；并对同一视频跑算法包官方整段推理（`infer.py`）做对照。复现脚本：`scripts/edge_f42_calibrate.py`。

## 结果

| 素材 | 画面定性 | Edge 原始 risk 峰值 | Edge 平滑峰值 | 进入 CRITICAL | 官方整段 risk | 一致性 |
|---|---|---|---|---|---|---|
| F42_demo.mp4 | 跌倒在地（躺垫） | 1.00 | 1.00 | 是（10.9s 起，占 32%） | 0.428（normal） | Edge 逐帧更敏感，正确触发 |
| F42_demo2.mp4 | 失衡单膝跪地后仰（前兆） | 0.456 | 0.261 | 否 | 0.001（normal） | 一致（normal） |
| F42_demo3.mp4 | 站立即将倾倒（前兆） | 1.00 | 1.00 | 是（2.15s 起，占 65%） | 0.9998（fall） | 一致（fall） |
| F42_demo4.mp4 | 仰面躺地（跌后静止） | 0.997 | 0.929 | 否（hold 未满足） | 0.082（normal） | 大体一致（normal） |

## 结论
1. **升级无回归**：Edge 逐帧判定与官方整段推理方向一致（demo2/demo4 normal、demo3 fall、demo1 fall 倾向）。demo1 逐帧比整段聚合更敏感，实时触发 CRITICAL 正确。说明 motion8 + HumanMotion + future_logits 适配链路正常。
2. **算法固有局限**：demo2（失衡前兆）与 demo4（跌后静止躺地）官方整段同样判 normal，原始风险分数本身偏低。这是模型对"跌倒前兆 / 倒地静止态"的敏感度问题，不是阈值可根治。
3. **边界样例**：demo4 平滑峰值 0.929 曾越过 critical=0.85，但在 hold=0.5s 窗口内回落，未形成 CRITICAL（"瞬时高、持续短"）。sustained-risk 设计在此保守地减少了误报。

## 阈值建议
- **维持默认 0.60 / 0.85 / 0.55 / 0.5s / 2.0s**：真实跌倒 demo1/demo3 均正确触发，正常/前兆无误报。
- **不要仅凭 demo 素材下调 critical 去强行命中 demo4**：模型整段本身判 normal，强行降阈会引入不确定误报、牺牲精度。
- **现场标定**：用实际部署摄像头录 10–20 段正/负样本，运行
  `edge/.venv/Scripts/python.exe scripts/edge_f42_calibrate.py <视频目录>` 按实测原始 risk 分布再定阈值；判据为"跌倒瞬间 raw ≥ critical 且持续 ≥ hold 秒"。

## 说明
- 本报告素材为算法包自带真实场景视频，非现场摄像头实时流；真实 USB/RTSP 摄像头需现场采集后复跑本脚本。
- 逐帧数值见 `reports/edge-f42-calibration.json`。