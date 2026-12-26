"""Evaluate a local PC-Bench manifest and complete prediction record."""
import argparse
import json

from picture_capture.quality.pc_bench import evaluate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("predictions")
    parser.add_argument("--split", choices=("train", "development", "test"), default="test")
    parser.add_argument("--tolerance", type=int, default=12)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.manifest, args.predictions, split=args.split,
                              tolerance=args.tolerance), ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
