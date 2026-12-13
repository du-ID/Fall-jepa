# Fall-JEPA-designed for ICT-v1.0-powered by V4.1

F42 预测未来 1 秒的跌倒风险。固定在左上角的英文面板显示状态、触发原因、综合风险分和模型概率。人体锁定后显示未来 8 个位置（每步 0.125 秒）；收集历史帧期间使用跟踪外推，F42 就绪后显示模型选中的运动轨迹。整段视频判定使用跨 clip 残差头。

在本目录运行以下 PowerShell 命令。演示按 Q 或 Esc 退出。

~~~powershell
python -m pip install -r requirements.txt
python infer.py --video ".\摄像头接入测试用视频源1.mp4" --display
python infer.py --camera 0 --display
python infer.py --video "D:\input.mp4" --output "D:\demo.mp4"
python infer.py --video "D:\input.mp4"
~~~

从 V4.1 导入完整 F42 权重并导出 ONNX，或使用外部数据一键训练。续训在训练命令后追加 `--resume`。

~~~powershell
$v = "E:\Project\Fall-JEPA\Fall-JEPA-V4.1"
python export.py --v41-root "$v"
python train.py --data-root "$v\data\kaggle" --manifest "$v\outputs\data\kaggle_manifest.csv" --ucf-root "$v\data\UCF101" --ucf-splits "$v\data\ucfTrainTestlist" --work-dir "E:\Training\F42"
~~~
