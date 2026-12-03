from __future__ import annotations

from typing import Literal

from pydantic import Field

from .models import StrictModel

ExportRange = Literal["canvas", "content", "viewport"]


class _ExportBoundsRequest(StrictModel):
    export_range: ExportRange = "content"
    x: float | None = None
    y: float | None = None
    width: float | None = Field(default=None, gt=0)
    height: float | None = Field(default=None, gt=0)
    padding: float = Field(default=24, ge=0, le=1000)


class PdfDocumentExportRequest(_ExportBoundsRequest):
    format: Literal["pdf"] = "pdf"
    paper_size: Literal["A4", "A3", "A2", "A1", "A0"] = "A3"
    orientation: Literal["portrait", "landscape"] = "landscape"
    layout: Literal["fit", "tile"] = "fit"
    margin_mm: float = Field(default=10, ge=5, le=50)
    frame: bool = True
    title_block: bool = True
    tile_scale: float = Field(default=1, ge=0.05, le=4)
    project_name: str | None = Field(default=None, max_length=120)
    drawing_number: str | None = Field(default=None, max_length=80)
    revision: str | None = Field(default=None, max_length=40)
    drawing_date: str | None = Field(default=None, max_length=40)


class DxfDocumentExportRequest(_ExportBoundsRequest):
    format: Literal["dxf"] = "dxf"
    units: Literal["unitless", "mm", "cm", "m", "in", "ft"] = "mm"
    scale: float = Field(default=1, gt=0, le=1000)


class DexpiDocumentExportRequest(StrictModel):
    format: Literal["dexpi_xml"] = "dexpi_xml"


DocumentExportRequest = PdfDocumentExportRequest | DxfDocumentExportRequest | DexpiDocumentExportRequest


class DocumentExportResult(StrictModel):
    document_id: str
    revision: int = Field(ge=0)
    format: Literal["pdf", "dxf", "dexpi_xml"]
    export_range: ExportRange
    filename: str
    media_type: str
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_base64: str = Field(min_length=1)
    page_count: int | None = Field(default=None, ge=1)
    paper_size: str = ""
    orientation: str = ""
    layout: str = ""
    entity_count: int | None = Field(default=None, ge=0)
    layer_count: int | None = Field(default=None, ge=0)
    units: str = ""
    scale: float | None = Field(default=None, gt=0)


class ProjectPackageExportRequest(StrictModel):
    evaluation_as_of: str = Field(min_length=1, max_length=100)
    member_pins: dict[str, int] = Field(min_length=1)


class ProjectPackageExportResult(StrictModel):
    project_id: str
    evaluation_as_of: str
    member_pins: dict[str, int]
    member_count: int = Field(ge=1)
    format: Literal["zip"] = "zip"
    filename: str
    media_type: str
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_base64: str = Field(min_length=1)
