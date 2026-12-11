"""Generate the deterministic Phase 4C five-modality P&ID corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from collections import Counter
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from agentcad.exporting import ExportBounds
from agentcad.multimodal_pid_corpus import (
    FAMILY_SPLITS,
    AnnotationBundle,
    RasterVariant,
    _pillow,
    bind_annotation_source,
    degrade_raster,
    materialize_scenario,
    normalized_content_digest,
    render_annotation_bundle,
    render_overlay,
    render_vector_and_qa,
    scenario_for_index,
    semantic_digest,
    semantic_document_projection,
)
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.svg import render_png
from agentcad.symbols import SymbolRegistry

VARIANTS = (
    "clean150",
    "clean200",
    "rotate",
    "gaussian",
    "salt_pepper",
    "jpeg",
    "monochrome",
    "linewidth_paper",
)


@dataclass(frozen=True)
class CorpusReport:
    sample_count: int
    passed: int
    alignment_failures: int
    manifest_sha256: str
    seed: int
    out: str
    backup_path: str | None = None


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _record(path: Path, payload: bytes, relative: str) -> dict[str, Any]:
    return {"path": relative, "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}


def _write(path: Path, payload: bytes, relative: str) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return _record(path, payload, relative)


def _dimensions(width: int, height: int, dpi: int) -> tuple[int, int]:
    scale = dpi / 96.0
    return max(1, round(width * scale)), max(1, round(height * scale))


def _check_bounds(bundle: AnnotationBundle) -> None:
    for row in bundle.coco["annotations"]:
        x, y, width, height = row["bbox"]
        if x < -1e-6 or y < -1e-6 or x + width > bundle.width + 1e-6 or y + height > bundle.height + 1e-6:
            raise ValueError(f"alignment failure: {row['element_id']} bbox exceeds image bounds")
    for row in bundle.ocr:
        x, y, width, height = row["bbox"]
        if x < -1e-6 or y < -1e-6 or x + width > bundle.width + 1e-6 or y + height > bundle.height + 1e-6:
            raise ValueError(f"alignment failure: {row['element_id']} OCR bbox exceeds image bounds")
    for row in bundle.ports:
        if not (0 <= row["x"] <= bundle.width and 0 <= row["y"] <= bundle.height):
            raise ValueError(f"alignment failure: {row['element_id']}.{row['port_id']} is outside the image")
    for route in bundle.routes:
        for x, y in route["points"]:
            if not (0 <= x <= bundle.width and 0 <= y <= bundle.height):
                raise ValueError(f"alignment failure: {route['connector_id']} leaves the image")


def _sample_files(index: int, registry: SymbolRegistry, seed: int = 20261210) -> tuple[dict[str, bytes], dict[str, Any], str]:
    with tempfile.TemporaryDirectory(prefix="multimodal-corpus-") as directory:
        service = DocumentService(SQLiteDocumentStore(Path(directory) / "corpus.db"), registry)
        scenario = scenario_for_index(index, registry=registry, seed=seed)
        bundle = materialize_scenario(scenario, service)
        document, graph, spec, split, family, prior_uses = bundle
        vector = render_vector_and_qa(document, graph, registry)
        if not vector.svg or not vector.dxf or not vector.dexpi:
            raise ValueError("missing modality: SVG/DXF/DEXPI must be non-empty")
        if not 5 <= len(spec.entities) <= 40:
            raise ValueError("scenario entity count is outside 5-40")
        if not 30 <= len(vector.qa["questions"]) <= 50:
            raise ValueError("scenario QA count is outside 30-50")
        expected_split = dict(FAMILY_SPLITS)[family]
        if split != expected_split:
            raise ValueError(f"family split mismatch: {family} maps to {expected_split}, got {split}")
        digest = semantic_digest(document, registry)
        bounds = ExportBounds(0, 0, document.canvas.width, document.canvas.height)
        width150, height150 = _dimensions(round(bounds.width), round(bounds.height), 150)
        width200, height200 = _dimensions(round(bounds.width), round(bounds.height), 200)
        clean150 = render_annotation_bundle(
            document,
            registry,
            view_box=bounds,
            image_width=width150,
            image_height=height150,
        )
        clean200 = render_annotation_bundle(
            document,
            registry,
            view_box=bounds,
            image_width=width200,
            image_height=height200,
            raster_file_name="raster/clean200.png",
        )
        png150 = render_png(document, registry, output_width=width150, output_height=height150, bounds=bounds)
        png200 = render_png(document, registry, output_width=width200, output_height=height200, bounds=bounds)
        clean150 = bind_annotation_source(clean150, png150)
        clean200 = bind_annotation_source(clean200, png200)
        variants = {
            "clean150": RasterVariant("clean150", png150, clean150, width150, height150),
            "clean200": RasterVariant("clean200", png200, clean200, width200, height200),
        }
        for name in VARIANTS[2:]:
            variants[name] = degrade_raster(png150, clean150, variant=name, seed=seed + index * 1009)
        files: dict[str, bytes] = {}
        for name, variant in variants.items():
            annotations = variant.annotations
            if (variant.width, variant.height) != (annotations.width, annotations.height):
                raise ValueError(f"alignment failure: {name} dimensions disagree")
            _check_bounds(annotations)
            image, _, _, _ = _pillow()
            with_image = image.open(BytesIO(variant.png_bytes))
            if with_image.size != (variant.width, variant.height):
                raise ValueError(f"alignment failure: {name} PNG dimensions disagree")
            prefix = f"annotations/{name}"
            files[f"{prefix}/coco.json"] = _json_bytes(annotations.coco)
            files[f"{prefix}/ports.json"] = _json_bytes(annotations.ports)
            files[f"{prefix}/routes.json"] = _json_bytes(annotations.routes)
            files[f"{prefix}/ocr.json"] = _json_bytes(annotations.ocr)
            files[f"{prefix}/transform.json"] = _json_bytes(
                {
                    "view_box": annotations.view_box,
                    "matrix": annotations.transform,
                    "width": annotations.width,
                    "height": annotations.height,
                    "source_png_sha256": annotations.source_png_sha256,
                    "document_digest": annotations.document_digest,
                }
            )
            files[f"{prefix}/overlay.png"] = render_overlay(variant.png_bytes, annotations)
            files[f"raster/{name}.png"] = variant.png_bytes
        files["annotations/yolo.txt"] = "\n".join(
            f"{row['class_id']} {row['x_center']:.8f} {row['y_center']:.8f} {row['width']:.8f} {row['height']:.8f}"
            for row in clean150.yolo
        ).encode("utf-8") + b"\n"
        files["annotations/yolo_classes.json"] = _json_bytes(clean150.yolo_classes)
        files["annotations/coco.json"] = _json_bytes(clean150.coco)
        files["annotations/ports.json"] = _json_bytes(clean150.ports)
        files["annotations/routes.json"] = _json_bytes(clean150.routes)
        files["annotations/ocr.json"] = _json_bytes(clean150.ocr)
        files["annotations/edges.json"] = _json_bytes(clean150.edges)
        files["annotations/transform.json"] = _json_bytes(
            {
                "view_box": clean150.view_box,
                "matrix": clean150.transform,
                "width": clean150.width,
                "height": clean150.height,
                "source_png_sha256": clean150.source_png_sha256,
                "document_digest": clean150.document_digest,
            }
        )
        files["annotations/overlay.png"] = render_overlay(png150, clean150)
        files["annotations/overlay-rotate.png"] = render_overlay(
            variants["rotate"].png_bytes,
            variants["rotate"].annotations,
        )
        files["semantic/spec.json"] = _json_bytes(semantic_document_projection(document, spec))
        files["semantic/intent_spec.json"] = spec.model_dump_json(indent=2).encode("utf-8")
        files["semantic/document.json"] = _json_bytes(
            document.model_dump(mode="json", exclude={"created_at", "updated_at"})
        )
        files["semantic/graph.json"] = graph.model_dump_json(indent=2).encode("utf-8")
        files["vector/drawing.svg"] = vector.svg
        files["vector/drawing.dxf"] = vector.dxf
        files["vector/drawing.dexpi.xml"] = vector.dexpi
        files["qa/questions.json"] = _json_bytes(vector.qa)
        manifest = {
            "sample_id": scenario.sample_id,
            "split": split,
            "family": family,
            "semantic_digest": digest,
            "content_digest": normalized_content_digest(document, registry),
            "qa_content_digest": hashlib.sha256(
                _json_bytes(
                    {
                        key: value
                        for key, value in vector.qa.items()
                        if key not in {"document_id", "revision", "quiz_digest"}
                    }
                )
            ).hexdigest(),
            "raster_sha256": hashlib.sha256(png150).hexdigest(),
            "qa_count": len(vector.qa["questions"]),
            "symbol_keys": sorted(
                {element.symbol_key for element in document.elements if element.type == "symbol"}
            ),
            "intent_symbol_keys": sorted({entity.symbol_key for entity in spec.entities}),
            "files": [],
            "transforms": {
                name: {
                    "matrix": variant.annotations.transform,
                    "width": variant.width,
                    "height": variant.height,
                    "source_png_sha256": variant.annotations.source_png_sha256,
                    "document_digest": variant.annotations.document_digest,
                    "requested_dpi": 150 if name == "clean150" else 200 if name == "clean200" else None,
                    "effective_dpi": round(variant.width * 96 / bounds.width, 6)
                    if name in {"clean150", "clean200"}
                    else None,
                }
                for name, variant in variants.items()
            },
        }
        return files, manifest, digest


def _commit_sample(staging: Path, files: dict[str, bytes], manifest: dict[str, Any]) -> None:
    sample_id = manifest["sample_id"]
    root = staging / sample_id
    root.mkdir(parents=True, exist_ok=True)
    for relative, payload in sorted(files.items()):
        record = _write(root / relative, payload, relative)
        manifest["files"].append(record)
    (root / "manifest.json").write_bytes(_json_bytes(manifest))
    for record in manifest["files"]:
        path = root / record["path"]
        if not path.is_file():
            raise ValueError(f"missing modality: {record['path']}")
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != record["sha256"] or path.stat().st_size != record["bytes"]:
            raise ValueError(f"file hash mismatch: {record['path']}")


def _recover_interrupted_commit(out: Path) -> None:
    out = Path(out)
    for record in sorted(out.parent.glob(f".{out.name}.commit-*.json")):
        payload = json.loads(record.read_text())
        backup = Path(payload["backup"])
        staging = Path(payload["staging"])
        if not out.exists() and backup.exists():
            os.replace(backup, out)
        elif not out.exists() and staging.exists():
            os.replace(staging, out)
        if not out.exists():
            raise FileNotFoundError(f"cannot recover corpus commit for {out}")
        if staging.exists():
            shutil.rmtree(staging)
        record.unlink(missing_ok=True)


def _install_staging_directory(staging: Path, out: Path) -> Path | None:
    if not out.exists():
        os.replace(staging, out)
        return None
    backup = out.parent / f".{out.name}.backup-{os.getpid()}"
    suffix = 1
    while backup.exists():
        backup = out.parent / f".{out.name}.backup-{os.getpid()}-{suffix}"
        suffix += 1
    record = out.parent / f".{out.name}.commit-{os.getpid()}.json"
    record.write_bytes(
        _json_bytes({"backup": str(backup), "staging": str(staging), "out": str(out)})
    )
    try:
        os.replace(out, backup)
        os.replace(staging, out)
    except BaseException:
        if not out.exists() and backup.exists():
            try:
                os.replace(backup, out)
            except BaseException:
                pass
        if out.exists():
            record.unlink(missing_ok=True)
        raise
    record.unlink(missing_ok=True)
    return backup


def generate_corpus(*, count: int, out: Path, seed: int, overwrite: bool = False) -> CorpusReport:
    if not 1 <= count <= 500:
        raise ValueError("count must be between 1 and 500")
    out = Path(out)
    _recover_interrupted_commit(out)
    if out.exists() and not overwrite:
        raise FileExistsError(f"refusing to overwrite existing corpus directory: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{out.name}.staging-", dir=out.parent))
    manifests = []
    digests: set[str] = set()
    content_digests: set[str] = set()
    qa_digests: set[str] = set()
    raster_digests: set[str] = set()
    try:
        registry = SymbolRegistry()
        for index in range(1, count + 1):
            files, manifest, digest = _sample_files(index, registry, seed)
            if digest in digests:
                raise ValueError(f"duplicate semantic digest: {digest}")
            digests.add(digest)
            for kind, value, seen in (
                ("document", manifest["content_digest"], content_digests),
                ("QA", manifest["qa_content_digest"], qa_digests),
                ("raster", manifest["raster_sha256"], raster_digests),
            ):
                if value in seen:
                    raise ValueError(f"duplicate normalized content: {kind} {value}")
                seen.add(value)
            _commit_sample(staging, files, manifest)
            manifests.append(manifest)
        split_counts = Counter(item["split"] for item in manifests)
        family_counts = Counter(item["family"] for item in manifests)
        expected_families = {
            family: count // len(FAMILY_SPLITS) + int(position < count % len(FAMILY_SPLITS))
            for position, (family, _) in enumerate(FAMILY_SPLITS)
        }
        expected_families = {family: amount for family, amount in expected_families.items() if amount}
        if dict(family_counts) != expected_families:
            raise ValueError(f"family count mismatch: {dict(family_counts)} != {expected_families}")
        expected_splits = Counter()
        for family, family_count in expected_families.items():
            expected_splits[dict(FAMILY_SPLITS)[family]] += family_count
        if split_counts != expected_splits:
            raise ValueError(f"split count mismatch: {dict(split_counts)} != {dict(expected_splits)}")
        covered = sorted({key for item in manifests for key in item["symbol_keys"]})
        if count == 500 and len(covered) != len(registry.list()):
            missing = sorted({definition.key for definition in registry.list()} - set(covered))
            raise ValueError(f"missing symbol coverage: {missing}")
        qa_counts = [item["qa_count"] for item in manifests]
        root_manifest = {
            "schema": "pid-agent.multimodal-corpus/1",
            "seed": seed,
            "sample_count": count,
            "split_counts": dict(sorted(split_counts.items())),
            "family_counts": dict(sorted(family_counts.items())),
            "symbol_coverage": {"covered": len(covered), "total": len(registry.list()), "keys": covered},
            "qa_min": min(qa_counts),
            "qa_max": max(qa_counts),
            "alignment_failures": 0,
            "samples": manifests,
        }
        manifest_bytes = _json_bytes(root_manifest)
        (staging / "manifest.json").write_bytes(manifest_bytes)
        backup = _install_staging_directory(staging, out)
        return CorpusReport(
            count,
            count,
            0,
            hashlib.sha256(manifest_bytes).hexdigest(),
            seed,
            str(out),
            str(backup) if backup is not None else None,
        )
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--out", type=Path, default=Path("research_examples/synthetic-multimodal-pid"))
    parser.add_argument("--seed", type=int, default=20261210)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    report = generate_corpus(count=args.count, out=args.out, seed=args.seed, overwrite=args.overwrite)
    payload = {
        "sample_count": report.sample_count,
        "passed": report.passed,
        "alignment_failures": report.alignment_failures,
        "manifest_sha256": report.manifest_sha256,
        "seed": report.seed,
        "out": report.out,
    }
    if report.backup_path is not None:
        payload["backup_path"] = report.backup_path
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_bytes(_json_bytes(payload))
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
