import argparse
import json
from pathlib import Path

from fall_jepa.config import default_config
from fall_jepa.inference import EdgePredictor, ROOT


def main():
    parser = argparse.ArgumentParser(description='F42 视频判定、低延迟预警与画面导出')
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--video', type=Path)
    inputs.add_argument('--camera', help='USB 摄像头编号或 RTSP 地址')
    parser.add_argument('--models', type=Path, default=ROOT / 'models')
    parser.add_argument('--human-weights', type=Path, default=ROOT / 'weights' / 'person_ssdlite320.pth')
    parser.add_argument('--threshold', type=float, default=.5)
    parser.add_argument('--display', action='store_true')
    parser.add_argument('--output', type=Path, help='带标注的 MP4 视频')
    parser.add_argument('--trace', type=Path, help='逐帧时间、报警与风险记录 JSONL')
    parser.add_argument('--realtime', action='store_true', help='按源帧率播放，推理仅取最新待处理帧')
    parser.add_argument('--max-frames', type=int, default=0)
    parser.add_argument('--threads', type=int, default=4)
    args = parser.parse_args()
    if args.video and not args.video.is_file():
        parser.error(f'找不到视频 {args.video}')
    if not args.human_weights.is_file():
        parser.error(f'缺少人体检测权重 {args.human_weights}')
    if not 0 <= args.threshold <= 1 or args.threads < 1 or args.max_frames < 0:
        parser.error('阈值范围为 0–1，线程数必须为正，帧数上限不能为负')
    files = [p.resolve() for p in (args.video, args.output, args.trace, args.human_weights) if p]
    if len(set(files)) != len(files):
        parser.error('输入和输出文件必须使用不同路径')
    import cv2
    import torch
    torch.set_num_threads(args.threads)
    cv2.setNumThreads(2)
    cfg = default_config().data
    cfg.human_weights = str(args.human_weights)
    demo = bool(args.camera is not None or args.display or args.realtime or args.output or args.trace)
    predictor = EdgePredictor(args.models, args.threshold, args.threads, live=demo)
    if demo:
        from fall_jepa.live import run_demo
        source = args.video if args.video else int(args.camera) if args.camera.isdigit() else args.camera
        result = run_demo(source, cfg, predictor, display=args.display, output=args.output,
                          realtime=args.display or args.realtime, threshold=args.threshold,
                          max_frames=args.max_frames, trace=args.trace)
    else:
        from fall_jepa.video_io import samples_for_inference
        result = predictor.predict(**samples_for_inference(args.video, cfg))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
