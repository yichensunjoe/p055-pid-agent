from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

from .engineering_ir import EngineeringGraph, document_content_hash
from .exporting import visible_elements
from .models import Document
from .multimodal_pid_corpus import _balanced_questions
from .pid_detector_dataset import (
    SYNTHETIC_VARIANTS,
    SourceImage,
    assert_source_isolation,
    load_detection_class_map,
    load_digitize_sources,
    load_synthetic_sources,
    verify_pid_detector_dataset,
)
from .pidqa_verifier import (
    PIDQA_SCHEMA,
    PIDQA_VERSION,
    PidqaAnswerKind,
    PidqaCategory,
    PidqaQuiz,
    _annotations,
    _digest,
    _display_name,
    _object_label,
    generate_pidqa_quiz,
)
from .raster_models import PixelBox

BlankValuePolicy = "blank_as_empty_list/v1"

ExternalCategory = Literal[
    "simple_counting",
    "spatial_counting",
    "spatial_connections",
    "value_tag_reading",
]
ResolutionStatus = Literal["resolved", "unresolved"]
SyntheticVariant = Literal[
    "clean150",
    "clean200",
    "rotate",
    "gaussian",
    "salt_pepper",
    "jpeg",
    "monochrome",
    "linewidth_paper",
]

_SHA256_PATTERN = r"^[0-9a-f]{64}$"
_CATEGORY_ORDER = {
    "simple_counting": 0,
    "spatial_counting": 1,
    "spatial_connections": 2,
    "value_tag_reading": 3,
}
_EXTERNAL_FILES = {
    "simple_counting": ("Simple Counting", "simple_counting.csv"),
    "spatial_counting": ("Spatial Counting", "spatial_counting.csv"),
    "spatial_connections": ("Spatial Connections", "spatial_connectivity.csv"),
    "value_tag_reading": ("Value", "value_based.csv"),
}
_EXTERNAL_HEADERS = {
    "simple_counting": [
        "P&ID_number",
        "Type",
        "Symbol_Class",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
    "spatial_counting": [
        "P&ID_number",
        "Type",
        "Symbol_XX",
        "Symbol_YY",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
    "spatial_connections": [
        "P&ID_number",
        "Type",
        "Symbol_XX",
        "Symbol_YY",
        "Symbol_ZZ",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
    "value_tag_reading": [
        "P&ID_number",
        "Type",
        "Symbol_Class",
        "Prefix",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
}
_EXTERNAL_TYPES = {
    "simple_counting": "Count",
    "spatial_counting": "Spatial-Count",
    "spatial_connections": "Spatial-Connection",
    "value_tag_reading": "Value-Based",
}
_EXTERNAL_CSV_SHA256 = {
    "simple_counting": "c948ca1b7970095eb719a13cf2bd207b9c70d25e76b3a7211c462df1872deec5",
    "spatial_counting": "2227d1410d07082727f5c38988a164344cb465ed672247b1a6cfc59e29c01090",
    "spatial_connections": "8a6a2d242e44379e95b77fc68f28a9878a866c0a41f6815096c3f0b38210ca40",
    "value_tag_reading": "3e4277d9a23595deeb9b425d6b5b9200a5c177307f91d07fc93648d240989e04",
}
_EXTERNAL_QUERY_FIELDS = {
    "simple_counting": {"symbol_class"},
    "spatial_counting": {"symbol_xx", "symbol_yy"},
    "spatial_connections": {"symbol_xx", "symbol_yy", "symbol_zz"},
    "value_tag_reading": {"symbol_class", "prefix"},
}


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class BenchmarkSource(_StrictModel):
    sample_key: StrictStr = Field(min_length=1)
    output_name: StrictStr = Field(min_length=1)
    source_split: Literal["val", "test"]
    output_group: Literal["external_val", "synthetic_test"]
    image_path: Path
    image_sha256: StrictStr = Field(pattern=_SHA256_PATTERN)
    variant: SyntheticVariant | None
    source_sample_id: StrictStr = Field(min_length=1)

    def model_post_init(self, __context: Any) -> None:
        if self.output_group == "external_val":
            if self.source_split != "val" or self.variant is not None:
                raise ValueError("external validation sources must use val without a variant")
            if not self.source_sample_id.isascii() or not self.source_sample_id.isdigit():
                raise ValueError("external source sample identity must be numeric")
            expected_name = f"digitize-val-{int(self.source_sample_id):06d}"
            expected_key = f"digitize:{self.source_sample_id}"
        else:
            if self.source_split != "test" or self.variant is None:
                raise ValueError("synthetic test sources require test split and a variant")
            if any(part in self.source_sample_id for part in ("/", "\\")):
                raise ValueError("invalid synthetic source sample identity")
            expected_name = f"{self.source_sample_id}-{self.variant}"
            expected_key = f"synthetic:{self.source_sample_id}:{self.variant}"
        if self.output_name != expected_name or self.sample_key != expected_key:
            raise ValueError("benchmark source key or output name does not match its source")


class BenchmarkSources(_StrictModel):
    external_validation: tuple[BenchmarkSource, ...] = Field(min_length=1)
    synthetic_test: tuple[BenchmarkSource, ...] = Field(min_length=1)
    detector_manifest_sha256: StrictStr = Field(pattern=_SHA256_PATTERN)
    synthetic_manifest_sha256: StrictStr = Field(pattern=_SHA256_PATTERN)

    @property
    def external_sheet_ids(self) -> set[int]:
        return {int(source.source_sample_id) for source in self.external_validation}

    def model_post_init(self, __context: Any) -> None:
        if any(source.output_group != "external_val" for source in self.external_validation):
            raise ValueError("external validation selection contains another output group")
        if any(source.output_group != "synthetic_test" for source in self.synthetic_test):
            raise ValueError("synthetic test selection contains another output group")
        for field_name in ("external_validation", "synthetic_test"):
            sources = getattr(self, field_name)
            for identity_field in ("sample_key", "output_name"):
                identities = [getattr(source, identity_field) for source in sources]
                if len(identities) != len(set(identities)):
                    raise ValueError(f"duplicate {identity_field} in {field_name}")
        external_keys = {source.sample_key for source in self.external_validation}
        synthetic_keys = {source.sample_key for source in self.synthetic_test}
        external_names = {source.output_name for source in self.external_validation}
        synthetic_names = {source.output_name for source in self.synthetic_test}
        if external_keys & synthetic_keys or external_names & synthetic_names:
            raise ValueError("external and synthetic benchmark selections are not disjoint")


class CandidateNode(_StrictModel):
    candidate_id: StrictStr = Field(min_length=1)
    canonical_class: StrictStr | None = None
    exact_symbol_key: StrictStr | None = None
    source_class_id: StrictInt | None = Field(default=None, ge=0)
    source_label: StrictStr | None = None
    kind: StrictStr | None = None
    tags: tuple[StrictStr, ...] = ()
    name: StrictStr | None = None
    resolution_status: ResolutionStatus
    box: PixelBox | None = None


class CandidateEdge(_StrictModel):
    candidate_id: StrictStr = Field(min_length=1)
    source_candidate_id: StrictStr = Field(min_length=1)
    target_candidate_id: StrictStr = Field(min_length=1)
    edge_class: Literal["process", "signal", "unknown"] = "unknown"
    resolution_status: ResolutionStatus
    flow_direction: Literal["forward", "reverse", "none", "unknown"] = "unknown"
    source_port: StrictStr | None = None
    target_port: StrictStr | None = None
    line_number: StrictStr | None = None
    nominal_diameter: StrictStr | None = None
    medium: StrictStr | None = None


class CandidateGraph(_StrictModel):
    nodes: tuple[CandidateNode, ...] = ()
    edges: tuple[CandidateEdge, ...] = ()

    def model_post_init(self, __context: Any) -> None:
        node_ids = [node.candidate_id for node in self.nodes]
        edge_ids = [edge.candidate_id for edge in self.edges]
        if len(node_ids) != len(set(node_ids)) or len(edge_ids) != len(set(edge_ids)):
            raise ValueError("candidate-local node and edge IDs must be unique")
        known = set(node_ids)
        if any(
            edge.source_candidate_id not in known or edge.target_candidate_id not in known
            for edge in self.edges
        ):
            raise ValueError("candidate edge references an unknown candidate node")


def _validate_external_query(category: ExternalCategory, query: dict[str, Any]) -> None:
    if set(query) != _EXTERNAL_QUERY_FIELDS[category]:
        raise ValueError(f"invalid public query fields for {category}")
    for field, value in query.items():
        if field == "prefix":
            if not isinstance(value, str) or not value:
                raise ValueError("external Value prefix must be a non-empty string")
        elif type(value) is not int or value < 0:
            raise ValueError(f"external query field {field} must be a non-negative integer")


class PublicExternalQuestion(_StrictModel):
    category: ExternalCategory
    sheet_id: StrictInt = Field(ge=0)
    csv_row_number: StrictInt = Field(ge=2)
    q_id: StrictInt = Field(ge=0)
    question: StrictStr = Field(min_length=1)
    query: dict[str, StrictInt | StrictStr]

    def model_post_init(self, __context: Any) -> None:
        _validate_external_query(self.category, self.query)


class ExternalQuestion(_StrictModel):
    category: ExternalCategory
    sheet_id: StrictInt = Field(ge=0)
    csv_row_number: StrictInt = Field(ge=2)
    q_id: StrictInt = Field(ge=0)
    question: StrictStr = Field(min_length=1)
    query: dict[str, StrictInt | StrictStr]
    ground_truth: StrictInt | StrictBool | list[StrictStr]
    cypher: StrictStr
    blank_value_policy: Literal["blank_as_empty_list/v1"] | None = None

    def model_post_init(self, __context: Any) -> None:
        _validate_external_query(self.category, self.query)
        if self.category in {"simple_counting", "spatial_counting"}:
            if type(self.ground_truth) is not int or self.ground_truth < 0:
                raise ValueError("external counting GT must be a non-negative integer")
        elif self.category == "spatial_connections":
            if type(self.ground_truth) is not bool:
                raise ValueError("external Spatial Connections GT must be Boolean")
        elif not isinstance(self.ground_truth, list) or any(
            not isinstance(value, str) for value in self.ground_truth
        ):
            raise ValueError("external Value GT must be a list of strings")
        if self.category != "value_tag_reading" and self.blank_value_policy is not None:
            raise ValueError("blank Value policy is only valid for Value questions")
        if self.blank_value_policy is not None and self.ground_truth != []:
            raise ValueError("blank Value policy requires an empty-list interpretation")

    def public_payload(self) -> PublicExternalQuestion:
        return PublicExternalQuestion(
            category=self.category,
            sheet_id=self.sheet_id,
            csv_row_number=self.csv_row_number,
            q_id=self.q_id,
            question=self.question,
            query=dict(self.query),
        )


class PublicQuestion(_StrictModel):
    sample_key: StrictStr = Field(min_length=1)
    output_name: StrictStr = Field(min_length=1)
    source_sample_id: StrictStr = Field(min_length=1)
    variant: SyntheticVariant
    question_index: StrictInt = Field(ge=0)
    question_id: StrictStr = Field(min_length=1)
    category: PidqaCategory
    prompt: StrictStr = Field(min_length=1)
    answer_kind: PidqaAnswerKind
    query: dict[str, StrictStr]


def _json_object(payload: bytes, description: str) -> dict[str, Any]:
    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key in {description}: {key}")
            result[key] = value
        return result

    try:
        value = json.loads(payload, object_pairs_hook=reject_duplicates)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"invalid JSON in {description}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{description} must be a JSON object")
    return value


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _check_source_against_mixed(
    sample: SourceImage,
    record: dict[str, Any],
    *,
    source_root: Path,
) -> None:
    expected_type = "digitize" if sample.variant is None else "synthetic"
    if (
        record["source_type"] != expected_type
        or record["source_id"] != sample.source_id
        or record["source_split"] != sample.source_split
        or record["output_group"] != sample.output_group
        or record["output_name"] != sample.output_name
        or record["variant"] != sample.variant
        or record["source_image"]["sha256"] != sample.image_sha256
    ):
        raise ValueError(f"source/mixed sample identity mismatch: {sample.output_name}")
    source_image = record["source_image"]
    source_annotation = record["source_annotation"]
    if expected_type == "digitize":
        image_path = PurePosixPath(source_image["path"])
        if image_path.name != sample.image_path.name:
            raise ValueError(f"source/mixed image path mismatch: {sample.output_name}")
    elif source_image["path"] != f"{sample.source_id}/raster/{sample.variant}.png":
        raise ValueError(f"source/mixed image path mismatch: {sample.output_name}")
    annotation_path = source_root / Path(*PurePosixPath(source_annotation["path"]).parts)
    payload = annotation_path.read_bytes()
    if (
        len(payload) != source_annotation["bytes"]
        or _sha256(payload) != source_annotation["sha256"]
    ):
        raise ValueError(f"source/mixed annotation identity mismatch: {sample.output_name}")


def _benchmark_source(sample: SourceImage) -> BenchmarkSource:
    if sample.output_group == "external_val":
        sample_key = f"digitize:{sample.source_id}"
    elif sample.output_group == "synthetic_test":
        sample_key = f"synthetic:{sample.source_id}:{sample.variant}"
    else:
        raise ValueError(f"training or model-selection source selected: {sample.output_name}")
    return BenchmarkSource(
        sample_key=sample_key,
        output_name=sample.output_name,
        source_split=sample.source_split,
        output_group=sample.output_group,
        image_path=sample.image_path,
        image_sha256=sample.image_sha256,
        variant=sample.variant,
        source_sample_id=sample.source_id,
    )


def load_benchmark_sources(
    mixed_root: Path,
    digitize_root: Path,
    synthetic_root: Path,
    *,
    expected_detector_manifest_sha256: str,
    expected_synthetic_manifest_sha256: str,
) -> BenchmarkSources:
    mixed_root = Path(mixed_root)
    digitize_root = Path(digitize_root)
    synthetic_root = Path(synthetic_root)
    report = verify_pid_detector_dataset(mixed_root)
    if report.manifest_sha256 != expected_detector_manifest_sha256:
        raise ValueError("detector dataset manifest SHA-256 mismatch")
    manifest = _json_object((mixed_root / "manifest.json").read_bytes(), "detector manifest")
    source_pins = manifest["sources"]
    if source_pins["synthetic"]["root_manifest_sha256"] != expected_synthetic_manifest_sha256:
        raise ValueError("synthetic root manifest SHA-256 mismatch")
    class_map = load_detection_class_map(mixed_root / "class-map.json")
    digitize = load_digitize_sources(
        digitize_root,
        class_map,
        expected_data_yaml_sha256=source_pins["digitize"]["data_yaml_sha256"],
    )
    synthetic = load_synthetic_sources(
        synthetic_root,
        class_map,
        expected_manifest_sha256=expected_synthetic_manifest_sha256,
    )
    all_sources = [*digitize, *synthetic]
    assert_source_isolation(all_sources)
    records = {
        (record["output_group"], record["output_name"]): record
        for record in manifest["samples"]
    }
    if len(records) != len(manifest["samples"]) or set(records) != {
        (sample.output_group, sample.output_name) for sample in all_sources
    }:
        raise ValueError("source and mixed sample inventories differ")
    for sample in all_sources:
        record = records[(sample.output_group, sample.output_name)]
        source_root = digitize_root if sample.variant is None else synthetic_root
        _check_source_against_mixed(sample, record, source_root=source_root)
    external = tuple(
        _benchmark_source(sample) for sample in digitize if sample.output_group == "external_val"
    )
    synthetic_test = tuple(
        _benchmark_source(sample)
        for sample in synthetic
        if sample.output_group == "synthetic_test"
    )
    return BenchmarkSources(
        external_validation=external,
        synthetic_test=synthetic_test,
        detector_manifest_sha256=report.manifest_sha256,
        synthetic_manifest_sha256=expected_synthetic_manifest_sha256,
    )


def _csv_integer(value: Any, description: str) -> int:
    if not isinstance(value, str) or not value.isascii() or not value.isdigit():
        raise ValueError(f"{description} must be a non-negative decimal integer")
    return int(value)


def _external_query(category: ExternalCategory, row: dict[str, str]) -> dict[str, int | str]:
    if category == "simple_counting":
        return {"symbol_class": _csv_integer(row["Symbol_Class"], "Symbol_Class")}
    if category == "spatial_counting":
        return {
            "symbol_xx": _csv_integer(row["Symbol_XX"], "Symbol_XX"),
            "symbol_yy": _csv_integer(row["Symbol_YY"], "Symbol_YY"),
        }
    if category == "spatial_connections":
        return {
            "symbol_xx": _csv_integer(row["Symbol_XX"], "Symbol_XX"),
            "symbol_yy": _csv_integer(row["Symbol_YY"], "Symbol_YY"),
            "symbol_zz": _csv_integer(row["Symbol_ZZ"], "Symbol_ZZ"),
        }
    prefix = row["Prefix"]
    if not prefix:
        raise ValueError("Value Prefix must be non-empty")
    return {
        "symbol_class": _csv_integer(row["Symbol_Class"], "Symbol_Class"),
        "prefix": prefix,
    }


def _external_ground_truth(
    category: ExternalCategory, raw: str, location: str
) -> tuple[int | bool | list[str], str | None]:
    if category in {"simple_counting", "spatial_counting"}:
        return _csv_integer(raw, f"GT at {location}"), None
    if category == "spatial_connections":
        if raw not in {"True", "False"}:
            raise ValueError(f"Spatial Connections GT must be True or False: {location}")
        return raw == "True", None
    if raw == "":
        return [], BlankValuePolicy
    try:
        value = ast.literal_eval(raw)
    except (SyntaxError, ValueError) as exc:
        raise ValueError(f"invalid Value GT list: {location}") from exc
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"Value GT must be a list of strings: {location}")
    return value, None


def load_external_questions(
    pidqa_root: Path, selected_sheet_ids: set[int]
) -> list[ExternalQuestion]:
    pidqa_root = Path(pidqa_root)
    if any(type(sheet_id) is not int or sheet_id < 0 for sheet_id in selected_sheet_ids):
        raise ValueError("selected sheet IDs must be non-negative integers")
    questions = []
    for category, (directory, filename) in _EXTERNAL_FILES.items():
        path = pidqa_root / directory / filename
        payload = path.read_bytes()
        if _sha256(payload) != _EXTERNAL_CSV_SHA256[category]:
            raise ValueError(f"PIDQA {category} CSV SHA-256 mismatch")
        try:
            text = payload.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError(f"PIDQA {category} CSV is not UTF-8") from exc
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if reader.fieldnames != _EXTERNAL_HEADERS[category]:
            raise ValueError(f"PIDQA {category} CSV schema mismatch")
        selected_counts = Counter()
        for csv_row_number, row in enumerate(reader, start=2):
            location = f"{path}:{csv_row_number}"
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"malformed PIDQA CSV row: {location}")
            sheet_id = _csv_integer(row["P&ID_number"], f"P&ID_number at {location}")
            if row["Type"] != _EXTERNAL_TYPES[category]:
                raise ValueError(f"PIDQA row Type mismatch: {location}")
            q_id = _csv_integer(row["Q_id"], f"Q_id at {location}")
            if sheet_id not in selected_sheet_ids:
                continue
            ground_truth, blank_policy = _external_ground_truth(
                category, row["GT"], location
            )
            question = ExternalQuestion(
                category=category,
                sheet_id=sheet_id,
                csv_row_number=csv_row_number,
                q_id=q_id,
                question=row["Question"],
                query=_external_query(category, row),
                ground_truth=ground_truth,
                cypher=row["Cypher"],
                blank_value_policy=blank_policy,
            )
            questions.append(question)
            selected_counts[sheet_id] += 1
        for sheet_id in sorted(selected_sheet_ids):
            if selected_counts[sheet_id] != 32:
                raise ValueError(
                    f"PIDQA {category} sheet {sheet_id} must contain exactly 32 rows"
                )
    questions.sort(
        key=lambda question: (
            _CATEGORY_ORDER[question.category],
            question.sheet_id,
            question.csv_row_number,
        )
    )
    return questions


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _manifest_file(
    source_root: Path,
    sample_id: str,
    manifest: dict[str, Any],
    relative: str,
) -> bytes:
    records = [record for record in manifest["files"] if record.get("path") == relative]
    if len(records) != 1:
        raise ValueError(f"missing or duplicate synthetic file record: {sample_id}/{relative}")
    record = records[0]
    path = source_root / sample_id / Path(*PurePosixPath(relative).parts)
    payload = path.read_bytes()
    if len(payload) != record.get("bytes") or _sha256(payload) != record.get("sha256"):
        raise ValueError(f"synthetic file hash or size mismatch: {sample_id}/{relative}")
    return payload


def _quiz_digest_payload(quiz: PidqaQuiz) -> dict[str, Any]:
    return {
        "schema": PIDQA_SCHEMA,
        "version": PIDQA_VERSION,
        "document_id": quiz.document_id,
        "revision": quiz.revision,
        "questions": [question.model_dump(mode="json") for question in quiz.questions],
    }


def _public_label_compiler(document: Document, graph: EngineeringGraph):
    visible_ids = {element.id for element in visible_elements(document)}
    annotations = _annotations(document, visible_ids)
    objects = [
        obj for obj in graph.objects if obj.primary_element_id in visible_ids
    ]
    by_element = {obj.primary_element_id: obj for obj in objects}
    by_engineering = {obj.engineering_id: obj for obj in objects}
    labels = {obj.engineering_id: _object_label(obj, annotations) for obj in objects}
    label_counts = Counter(label for label in labels.values() if label)
    names = {obj.engineering_id: _display_name(obj, annotations) for obj in objects}
    name_counts = Counter(name for name in names.values() if name)
    tag_counts = Counter(obj.tag for obj in objects if obj.tag)

    def element_label(element_id: str) -> str:
        obj = by_element.get(element_id)
        if obj is None:
            raise ValueError(f"cannot compile hidden or unknown element reference: {element_id}")
        label = labels[obj.engineering_id]
        if not label or label_counts[label] != 1:
            raise ValueError(f"element reference has no unique visible label: {element_id}")
        return label

    visible_process_edges = [
        edge
        for edge in graph.edges
        if edge.edge_class == "process" and edge.connector_id in visible_ids
    ]

    def visible_connection_labels(edge) -> tuple[str, str] | None:
        source = by_engineering.get(edge.source_engineering_id)
        target = by_engineering.get(edge.target_engineering_id)
        if source is None or target is None:
            return None
        source_label = labels[source.engineering_id]
        target_label = labels[target.engineering_id]
        if (
            not source_label
            or not target_label
            or label_counts[source_label] != 1
            or label_counts[target_label] != 1
        ):
            return None
        return source_label, target_label

    public_connection_counts = Counter(
        pair
        for edge in visible_process_edges
        if (pair := visible_connection_labels(edge)) is not None
    )

    def connection_labels(connector_id: str) -> tuple[str, str]:
        matches = [edge for edge in visible_process_edges if edge.connector_id == connector_id]
        if len(matches) != 1:
            raise ValueError(f"connector reference is missing or ambiguous: {connector_id}")
        pair = visible_connection_labels(matches[0])
        if pair is None:
            raise ValueError(f"connector has a hidden or ambiguous endpoint: {connector_id}")
        if public_connection_counts[pair] != 1:
            raise ValueError(f"ambiguous public connector reference: {pair}")
        return pair

    def compile_query(question) -> dict[str, str]:
        query = question.query
        subject = query.get("subject")
        if subject == "symbol_count":
            if set(query) != {"subject", "kind", "symbol_key"}:
                raise ValueError("invalid symbol_count query")
            return dict(query)
        if subject in {"degree", "direct_connections"}:
            if set(query) != {"subject", "element_id"}:
                raise ValueError(f"invalid {subject} query")
            return {"subject": subject, "element_label": element_label(query["element_id"])}
        if subject == "directed_path":
            if set(query) != {"subject", "source_element_id", "target_element_id"}:
                raise ValueError("invalid directed_path query")
            return {
                "subject": subject,
                "source_label": element_label(query["source_element_id"]),
                "target_label": element_label(query["target_element_id"]),
            }
        if subject == "object_value":
            obj = by_element.get(query.get("element_id"))
            field = query.get("field")
            if obj is None:
                raise ValueError("object_value references an unknown object")
            if field == "tag":
                if set(query) != {"subject", "element_id", "field", "subject_name"}:
                    raise ValueError("invalid object tag query")
                name = names[obj.engineering_id]
                if not name or name != query["subject_name"] or name_counts[name] != 1:
                    raise ValueError("object tag query has no unique visible name")
                return {"subject": subject, "field": field, "subject_name": name}
            if field == "name":
                expected = {
                    "subject",
                    "element_id",
                    "field",
                    "subject_tag",
                    "name_line_count",
                    "name_character_count",
                }
                if set(query) != expected:
                    raise ValueError("invalid object name query")
                if not obj.tag or obj.tag != query["subject_tag"] or tag_counts[obj.tag] != 1:
                    raise ValueError("object name query has no unique visible tag")
                return {"subject": subject, "field": field, "subject_tag": obj.tag}
            raise ValueError(f"unsupported object_value field: {field}")
        if subject in {"line_value", "flow_direction"}:
            expected = {"subject", "connector_id"}
            if subject == "line_value":
                expected.add("field")
            if set(query) != expected:
                raise ValueError(f"invalid {subject} query")
            source_label, target_label = connection_labels(query["connector_id"])
            compiled = {
                "subject": subject,
                "source_label": source_label,
                "target_label": target_label,
            }
            if subject == "line_value":
                compiled["field"] = query["field"]
            return compiled
        raise ValueError(f"unsupported synthetic query subject: {subject}")

    return compile_query


def _public_question_id(
    *, category: str, prompt: str, answer_kind: str, query: dict[str, str]
) -> str:
    payload = {
        "category": category,
        "prompt": prompt,
        "answer_kind": answer_kind,
        "query": query,
    }
    return "pidqa_public_" + _digest(payload)[:32]


def _compile_public_quiz(questions, compile_query):
    compiled = []
    public_identities = set()
    for question in questions:
        public_query = compile_query(question)
        public_question_id = _public_question_id(
            category=question.category,
            prompt=question.prompt,
            answer_kind=question.answer_kind,
            query=public_query,
        )
        if public_question_id in public_identities:
            raise ValueError("duplicate public question identity within sample")
        public_identities.add(public_question_id)
        compiled.append((question, public_query, public_question_id))
    return compiled


def load_synthetic_questions(
    source_root: Path, selected_sources: list[BenchmarkSource]
) -> list[PublicQuestion]:
    source_root = Path(source_root)
    if not selected_sources or any(not isinstance(item, BenchmarkSource) for item in selected_sources):
        raise ValueError("selected synthetic sources must be BenchmarkSource instances")
    if any(item.output_group != "synthetic_test" for item in selected_sources):
        raise ValueError("synthetic QA selection contains a non-test source")
    by_source: dict[str, dict[str, BenchmarkSource]] = {}
    for source in selected_sources:
        variants = by_source.setdefault(source.source_sample_id, {})
        if source.variant in variants:
            raise ValueError(f"duplicate selected synthetic variant: {source.sample_key}")
        variants[source.variant] = source
    if any(set(variants) != set(SYNTHETIC_VARIANTS) for variants in by_source.values()):
        raise ValueError("each selected synthetic source must include all eight variants")
    root_manifest = _json_object(
        (source_root / "manifest.json").read_bytes(), "synthetic root manifest"
    )
    if root_manifest.get("schema") != "pid-agent.multimodal-corpus/1":
        raise ValueError("unsupported synthetic corpus schema")
    declarations = root_manifest.get("samples")
    if not isinstance(declarations, list):
        raise ValueError("synthetic root manifest samples must be a list")
    public_questions = []
    for sample_id in sorted(by_source):
        matches = [item for item in declarations if item.get("sample_id") == sample_id]
        if len(matches) != 1:
            raise ValueError(f"missing or duplicate synthetic declaration: {sample_id}")
        declaration = matches[0]
        sample_manifest = _json_object(
            (source_root / sample_id / "manifest.json").read_bytes(),
            f"{sample_id}/manifest.json",
        )
        if sample_manifest != declaration or declaration.get("split") != "test":
            raise ValueError(f"synthetic declaration drift or cross-split QA: {sample_id}")
        document = Document.model_validate(
            _json_object(
                _manifest_file(source_root, sample_id, declaration, "semantic/document.json"),
                f"{sample_id}/semantic/document.json",
            )
        )
        graph = EngineeringGraph.model_validate(
            _json_object(
                _manifest_file(source_root, sample_id, declaration, "semantic/graph.json"),
                f"{sample_id}/semantic/graph.json",
            )
        )
        quiz_bytes = _manifest_file(source_root, sample_id, declaration, "qa/questions.json")
        quiz = PidqaQuiz.model_validate(_json_object(quiz_bytes, f"{sample_id}/qa/questions.json"))
        if (
            quiz.document_id != document.id
            or quiz.revision != document.revision
            or graph.document_id != document.id
            or graph.revision != document.revision
            or graph.content_hash != document_content_hash(document)
        ):
            raise ValueError(f"synthetic quiz/document identity mismatch: {sample_id}")
        if quiz.quiz_digest != _digest(_quiz_digest_payload(quiz)):
            raise ValueError(f"synthetic quiz digest mismatch: {sample_id}")
        if declaration.get("qa_count") != len(quiz.questions):
            raise ValueError(f"synthetic quiz count mismatch: {sample_id}")
        qa_content = {
            key: value
            for key, value in quiz.model_dump(mode="json", by_alias=True).items()
            if key not in {"document_id", "revision", "quiz_digest"}
        }
        if declaration.get("qa_content_digest") != _sha256(_json_bytes(qa_content)):
            raise ValueError(f"synthetic QA content digest mismatch: {sample_id}")
        expected_questions = _balanced_questions(
            generate_pidqa_quiz(document, graph).questions, 50
        )
        if not 30 <= len(quiz.questions) <= 50 or [
            question.model_dump(mode="json") for question in quiz.questions
        ] != [question.model_dump(mode="json") for question in expected_questions]:
            raise ValueError(f"delivered quiz is not the balanced source quiz: {sample_id}")
        compile_query = _public_label_compiler(document, graph)
        compiled_questions = _compile_public_quiz(quiz.questions, compile_query)
        for variant in SYNTHETIC_VARIANTS:
            source = by_source[sample_id][variant]
            expected_path = source_root / sample_id / "raster" / f"{variant}.png"
            if source.image_path.resolve() != expected_path.resolve():
                raise ValueError(f"synthetic selected image path mismatch: {source.sample_key}")
            image_bytes = _manifest_file(
                source_root, sample_id, declaration, f"raster/{variant}.png"
            )
            if _sha256(image_bytes) != source.image_sha256:
                raise ValueError(f"synthetic selected image SHA-256 mismatch: {source.sample_key}")
            for question_index, (question, public_query, public_question_id) in enumerate(
                compiled_questions
            ):
                public_questions.append(
                    PublicQuestion(
                        sample_key=source.sample_key,
                        output_name=source.output_name,
                        source_sample_id=source.source_sample_id,
                        variant=source.variant,
                        question_index=question_index,
                        question_id=public_question_id,
                        category=question.category,
                        prompt=question.prompt,
                        answer_kind=question.answer_kind,
                        query=public_query,
                    )
                )
    return public_questions


__all__ = [
    "BenchmarkSource",
    "BenchmarkSources",
    "BlankValuePolicy",
    "CandidateEdge",
    "CandidateGraph",
    "CandidateNode",
    "ExternalQuestion",
    "PublicExternalQuestion",
    "PublicQuestion",
    "load_benchmark_sources",
    "load_external_questions",
    "load_synthetic_questions",
]
