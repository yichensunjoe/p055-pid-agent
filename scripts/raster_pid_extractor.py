"""Extract one raster P&ID image or one explicitly selected PDF page to a packet."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

from agentcad.raster_plugins import (
    TesseractRasterOcr,
    UltralyticsRasterDetector,
    extract_raster_packet,
)

PDF_RENDER_DPI = 300
PDF_RENDER_TIMEOUT_SECONDS = 60.0


def _render_pdf_page(source_bytes: bytes, *, page: int) -> bytes:
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ValueError("PDF page must be a positive integer")
    executable = shutil.which("pdftoppm")
    if executable is None:
        raise RuntimeError("pdftoppm executable not found")
    with tempfile.TemporaryDirectory(prefix="raster-pid-pdf-") as directory:
        source = Path(directory) / "source.pdf"
        prefix = Path(directory) / "rendered"
        source.write_bytes(source_bytes)
        command = [
            executable,
            "-f",
            str(page),
            "-l",
            str(page),
            "-r",
            str(PDF_RENDER_DPI),
            "-png",
            "-singlefile",
            str(source),
            str(prefix),
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                timeout=PDF_RENDER_TIMEOUT_SECONDS,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"pdftoppm timed out while rendering page {page}") from exc
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"pdftoppm failed for page {page} with exit code {result.returncode}: {detail}"
            )
        rendered = prefix.with_suffix(".png")
        if not rendered.is_file():
            raise RuntimeError(f"pdftoppm did not produce a raster for page {page}")
        return rendered.read_bytes()


def _packet_json_bytes(packet) -> bytes:
    return (
        json.dumps(
            packet.model_dump(mode="json", by_alias=True),
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}-",
        suffix=".tmp",
        dir=path.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _validate_output_destination(output: Path, protected_inputs: tuple[Path, ...]) -> None:
    resolved_output = output.resolve()
    if any(resolved_output == path.resolve() for path in protected_inputs):
        raise ValueError("output must not replace an input, checkpoint, or class map")
    if os.path.lexists(output) and (output.is_symlink() or not output.is_file()):
        raise ValueError("existing output must be a regular non-symlink file")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="one raster image or one PDF")
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--class-map", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--page", type=int, help="required one-based page for PDF input")
    parser.add_argument("--language", default="eng", help="Tesseract language (default: eng)")
    parser.add_argument("--ocr-timeout", type=float, default=30.0)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _validate_output_destination(
        args.out,
        (args.input, args.checkpoint, args.class_map),
    )
    source_bytes = args.input.read_bytes()
    is_pdf = args.input.suffix.lower() == ".pdf"
    if is_pdf:
        if args.page is None:
            parser.error("--page is required for PDF input")
        page = args.page
        image_bytes = _render_pdf_page(source_bytes, page=page)
        packet_source = source_bytes
    else:
        if args.page not in (None, 1):
            parser.error("--page must be 1 for image input")
        page = 1
        image_bytes = source_bytes
        packet_source = None

    detector = UltralyticsRasterDetector(args.checkpoint, args.class_map)
    ocr = TesseractRasterOcr(language=args.language, timeout_seconds=args.ocr_timeout)
    packet = extract_raster_packet(
        image_bytes,
        source_bytes=packet_source,
        page=page,
        detector=detector,
        ocr=ocr,
    )
    _atomic_write(args.out, _packet_json_bytes(packet))
    print(
        json.dumps(
            {
                "out": str(args.out),
                "page": page,
                "source_sha256": packet.source_sha256,
                "image_sha256": packet.image_sha256,
                "observation_count": sum(
                    len(group)
                    for group in (
                        packet.detections,
                        packet.texts,
                        packet.routes,
                        packet.connections,
                        packet.issues,
                    )
                ),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
