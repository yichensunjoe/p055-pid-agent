"""Prepare a framework training view or train the P&ID detector on Apple MPS."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from agentcad.raster_training import prepare_training_view, train_pid_detector


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    prepare = commands.add_parser("prepare", help="copy and remap the detector training view")
    prepare.add_argument("--dataset-root", type=Path, required=True)
    prepare.add_argument("--out", type=Path, required=True)

    train = commands.add_parser("train", help="run pinned Ultralytics training on MPS")
    train.add_argument("--training-view", type=Path, required=True)
    train.add_argument("--weights", type=Path, required=True)
    train.add_argument("--out", type=Path, required=True)
    train.add_argument("--epochs", type=int, default=12)
    train.add_argument("--imgsz", type=int, default=960)
    train.add_argument("--batch", type=int, default=4)
    train.add_argument("--device", default="mps")
    train.add_argument("--seed", type=int, default=20261211)
    args = parser.parse_args()

    if args.command == "prepare":
        report = prepare_training_view(args.dataset_root, args.out)
        payload = {
            "out": str(report.out),
            "manifest": str(report.manifest_path),
            "manifest_sha256": report.manifest_sha256,
            "source_manifest_sha256": report.source_manifest_sha256,
            "class_map_sha256": report.class_map_sha256,
            "mapping_sha256": report.mapping.mapping_sha256,
            "group_counts": report.group_counts,
            "sample_count": report.sample_count,
            "detection_count": report.detection_count,
        }
    else:
        result = train_pid_detector(
            args.training_view,
            args.weights,
            args.out,
            epochs=args.epochs,
            imgsz=args.imgsz,
            batch=args.batch,
            device=args.device,
            seed=args.seed,
        )
        payload = {
            "out": str(result.out),
            "result": str(result.result_path),
            "result_sha256": result.result_sha256,
            "log": str(result.log),
            "best_checkpoint": str(result.best_checkpoint),
            "best_checkpoint_sha256": result.best_checkpoint_sha256,
            "last_checkpoint": str(result.last_checkpoint),
            "last_checkpoint_sha256": result.last_checkpoint_sha256,
            "weights_sha256": result.weights_sha256,
            "training_view_manifest_sha256": result.training_view_manifest_sha256,
            "data_config_sha256": result.data_config_sha256,
            "configuration": result.configuration,
            "environment": result.environment,
        }
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
