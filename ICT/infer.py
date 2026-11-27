import argparse
import json
from pathlib import Path

from fall_jepa.inference import EdgePredictor
from fall_jepa.video_io import samples_for_inference


def main():
    parser = argparse.ArgumentParser(description='B41_HEAD video inference')
    parser.add_argument('--video', required=True, type=Path)
    parser.add_argument('--models', type=Path, default=Path(__file__).resolve().parent / 'models')
    parser.add_argument('--threshold', type=float, default=.5)
    args = parser.parse_args()
    if not args.video.is_file():
        parser.error(f'video does not exist: {args.video}')
    if not 0 <= args.threshold <= 1:
        parser.error('--threshold must be between 0 and 1')
    samples = samples_for_inference(args.video)
    result = EdgePredictor(args.models, args.threshold).predict(**samples)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
