"""Build or independently verify frozen, source-only raster prediction bundles."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from agentcad.raster_predictions import (
    RasterInferenceThresholds,
    build_prediction_bundle,
    build_prediction_source_index,
    prediction_identity_from_plugins,
    verify_prediction_bundle,
)


def _identity_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--class-map", type=Path, required=True)
    parser.add_argument("--device", default="mps")
    parser.add_argument("--imgsz", type=int, default=960)
    parser.add_argument("--detector-confidence", type=float, default=0.25)
    parser.add_argument("--detector-iou", type=float, default=0.7)
    parser.add_argument("--low-confidence", type=float, default=0.5)
    parser.add_argument("--ocr-language", default="eng")
    parser.add_argument("--ocr-timeout-seconds", type=float, default=30.0)


def _real_plugins(args: argparse.Namespace):
    from agentcad.raster_predictions import (
        MpsUltralyticsRasterDetector,
        PredictionTesseractRasterOcr,
    )

    thresholds = RasterInferenceThresholds(
        detector_confidence=args.detector_confidence,
        detector_iou=args.detector_iou,
        low_confidence=args.low_confidence,
    )
    detector = MpsUltralyticsRasterDetector(
        args.checkpoint,
        args.class_map,
        device=args.device,
        imgsz=args.imgsz,
        thresholds=thresholds,
    )
    ocr = PredictionTesseractRasterOcr(
        language=args.ocr_language,
        timeout_seconds=args.ocr_timeout_seconds,
    )
    return detector, ocr


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    index = commands.add_parser("index", help="sanitize held-out source metadata before inference")
    index.add_argument("--dataset-manifest", type=Path, required=True)
    index.add_argument("--out", type=Path, required=True)

    build = commands.add_parser("build", help="run real MPS detector, Tesseract and geometry inference")
    build.add_argument("--source-index", type=Path, required=True)
    build.add_argument("--image-root", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    _identity_arguments(build)

    verify = commands.add_parser("verify", help="freshly reload checkpoint and verify a frozen bundle")
    verify.add_argument("--source-index", type=Path, required=True)
    verify.add_argument("--image-root", type=Path, required=True)
    verify.add_argument("--bundle", type=Path, required=True)
    _identity_arguments(verify)

    args = parser.parse_args()
    if args.command == "index":
        source_index = build_prediction_source_index(args.dataset_manifest, args.out)
        payload = {
            "out": str(args.out),
            "source_index_sha256": hashlib.sha256(args.out.read_bytes()).hexdigest(),
            "dataset_manifest_sha256": source_index.dataset_manifest_sha256,
            "class_map_sha256": source_index.class_map_sha256,
            "group_counts": source_index.group_counts,
            "sample_count": len(source_index.samples),
        }
    else:
        detector, ocr = _real_plugins(args)
        if args.command == "build":
            report = build_prediction_bundle(
                source_index_path=args.source_index,
                image_root=args.image_root,
                detector=detector,
                ocr=ocr,
                out=args.out,
            )
            payload = {
                "out": str(report.out),
                "bundle_sha256": report.bundle_sha256,
                "source_index_sha256": report.source_index_sha256,
                "prediction_count": report.prediction_count,
                "group_counts": report.group_counts,
                "identity": report.identity.model_dump(mode="json"),
            }
        else:
            identity = prediction_identity_from_plugins(detector, ocr)
            bundle = verify_prediction_bundle(
                bundle_path=args.bundle,
                source_index_path=args.source_index,
                image_root=args.image_root,
                checkpoint_path=args.checkpoint,
                class_map_path=args.class_map,
                expected_identity=identity,
            )
            payload = {
                "bundle": str(args.bundle),
                "bundle_sha256": hashlib.sha256(args.bundle.read_bytes()).hexdigest(),
                "source_index_sha256": bundle.source_index_sha256,
                "prediction_count": bundle.prediction_count,
                "group_counts": bundle.group_counts,
                "fresh_checkpoint_sha256": identity.checkpoint_sha256,
                "identity": identity.model_dump(mode="json"),
                "verified": True,
            }
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
