import argparse
import json
from pathlib import Path

from fall_jepa.config import PACKAGE_NAME, default_config


ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=PACKAGE_NAME)
    parser.add_argument('--data-root', required=True, type=Path)
    parser.add_argument('--ucf-root', required=True, type=Path)
    parser.add_argument('--ucf-splits', required=True, type=Path)
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--work-dir', type=Path, required=True)
    parser.add_argument('--batch-size', type=int, default=32)
    parser.add_argument('--video-batch-size', type=int, default=8)
    parser.add_argument('--workers', type=int, default=0)
    parser.add_argument('--device', default='cuda')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    if args.batch_size < 1 or args.video_batch_size < 1 or args.workers < 0:
        parser.error('batch size must be positive and workers must be nonnegative')
    for path in (args.data_root, args.ucf_root, args.ucf_splits):
        if not path.is_dir():
            parser.error(f'directory does not exist: {path}')
    if args.manifest and not args.manifest.is_file():
        parser.error(f'manifest does not exist: {args.manifest}')
    work = args.work_dir.resolve()
    inputs = [args.data_root.resolve(), args.ucf_root.resolve(), args.ucf_splits.resolve()]
    if work == ROOT or work.is_relative_to(ROOT) or any(
            work == path or work.is_relative_to(path) for path in inputs):
        parser.error('--work-dir must be outside the code package and input data directories')
    cfg = default_config()
    cfg.data.data_root = str(args.data_root.resolve())
    cfg.data.metadata_csv = str(args.manifest.resolve()) if args.manifest else ''
    cfg.data.split_manifest = cfg.data.metadata_csv
    cfg.data.clip_cache_dir = str(work / 'cache' / 'clips')
    cfg.data.video_meta_cache = str(work / 'cache' / 'video_metadata.json')
    cfg.data.event_cache_path = str(work / 'cache' / 'weak_events.json')
    cfg.data.num_workers = args.workers
    cfg.data.video_train_num_workers = args.workers
    cfg.data.video_eval_num_workers = args.workers
    cfg.pretrain.data_root = str(args.ucf_root.resolve())
    cfg.pretrain.split_dir = str(args.ucf_splits.resolve())
    cfg.pretrain.output_dir = str(work / 'pretrain')
    cfg.train.batch_size = cfg.pretrain.batch_size = args.batch_size
    cfg.train.video_batch_size = args.video_batch_size
    cfg.train.eval_video_batch_size = args.video_batch_size
    cfg.smoke = args.smoke
    if args.smoke:
        cfg.pretrain.max_updates = 1
        cfg.pretrain.warmup_updates = 0
        cfg.pretrain.val_batches = 1
        cfg.train.epochs = cfg.train.head_epochs = 1
        cfg.train.max_steps_per_epoch = 1
        cfg.max_val_batches = 0
    work.mkdir(parents=True, exist_ok=True)
    signature = cfg.to_dict()
    signature['device'] = args.device
    contract = work / 'training_config.json'
    if contract.exists():
        previous = json.loads(contract.read_text(encoding='utf-8'))
        if not args.resume:
            parser.error(f'work directory already contains a training run; use --resume or a new directory: {work}')
        if previous != signature:
            parser.error('--resume requires the same data, batch sizes, device, and training configuration')
    else:
        contract.write_text(json.dumps(signature, ensure_ascii=False, indent=2), encoding='utf-8')
    import torch
    from fall_jepa.training import run_pretraining, run_backbone_training, run_head_training
    device = torch.device(args.device)
    if device.type == 'cuda' and not torch.cuda.is_available():
        parser.error('CUDA is unavailable; install CUDA PyTorch or choose --device cpu')
    torch.set_num_threads(cfg.runtime.cpu_threads)
    print('[1/3] UCF101 pretraining', flush=True)
    pretrain = run_pretraining(cfg, work, device, resume=args.resume)
    print('[2/3] B41 backbone training', flush=True)
    backbone = run_backbone_training(cfg, work, device, pretrain, resume=args.resume)
    print('[3/3] B41 frozen backbone + cross-clip head training', flush=True)
    head = run_head_training(cfg, work, device, backbone, resume=args.resume)
    if args.smoke:
        print(f'Smoke completed. Temporary weights: {head}', flush=True)
        return
    from fall_jepa.export import publish_checkpoint, export_models
    checkpoint = ROOT / 'weights' / 'B41_head.pt'
    publish_checkpoint(head, checkpoint)
    export_models(checkpoint, ROOT / 'models')
    print(f'Completed: {checkpoint}', flush=True)


if __name__ == '__main__':
    main()
