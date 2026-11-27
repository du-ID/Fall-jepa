# Fall-JEPA-designed for ICT-v1.0-powered by V4.1

固定使用 V4.1 的 B41_HEAD：UCF101 自监督预训练 → B41 主体训练 → 冻结主体并自动训练跨 clip 头 → 导出 ONNX。支持视频跌倒风险与未来风险推理。

在本目录运行（Python 3.10+；训练使用 CUDA 版 PyTorch）：

```powershell
python -m pip install -r requirements.txt
python train.py --data-root "D:\datasets\kaggle" --ucf-root "D:\datasets\UCF101" --ucf-splits "D:\datasets\ucfTrainTestlist" --work-dir "D:\training\B41"
python infer.py --video "D:\videos\input.mp4"
python export.py
```

训练数据从外部目录读取；可用 `--manifest "划分清单.csv"` 指定视频划分，断点续训使用原命令追加 `--resume`。最终权重为 `weights/B41_head.pt`；端侧推理依次使用 `models/B41_clip.onnx` 和 `models/B41_head.onnx`。
