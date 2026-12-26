"""Evaluate a local PC-Bench manifest and complete prediction record."""
import argparse
import json

from picture_capture.quality.pc_bench import compare_runs, evaluate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("predictions")
    parser.add_argument("--split", choices=("train", "development", "test"), default="test")
    parser.add_argument("--tolerance", type=int, default=12)
    parser.add_argument("--baseline", help="compare complete baseline predictions on the same manifest")
    parser.add_argument("--page-details", action="store_true", help="include anonymized page-level scores")
    args = parser.parse_args()
    if args.baseline:
        report = compare_runs(args.manifest, args.baseline, args.predictions,
                              split=args.split, tolerance=args.tolerance)
    else:
        report = evaluate(args.manifest, args.predictions, split=args.split,
                          tolerance=args.tolerance, page_details=args.page_details)
    print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
