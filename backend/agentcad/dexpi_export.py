"""Deterministic, clean-room DEXPI / Proteus XML export and readback verification."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from typing import Any

from .dexpi_mapping import component_for
from .engineering_ir import EngineeringGraph, EngineeringObject, build_engineering_graph
from .models import Document
from .symbols import SymbolRegistry

DEXPI_EXPORT_VERSION = "dexpi-export/1"


def _attrs(element: ET.Element, values: dict[str, str]) -> None:
    for name, value in values.items():
        if value is not None and value != "":
            element.set(name, str(value))


def _generic_attributes(parent: ET.Element, values: dict[str, Any]) -> None:
    attributes = ET.SubElement(
        parent, "GenericAttributes", {"Number": str(len(values)), "Set": "DexpiAttributes"}
    )
    for name in sorted(values):
        value = values[name]
        ET.SubElement(
            attributes,
            "GenericAttribute",
            {
                "Name": name,
                "Value": "" if value is None else str(value),
                "Format": "string",
            },
        )


def _object_element(obj: EngineeringObject) -> ET.Element:
    if obj.kind == "valve":
        component_class, uri, _ = component_for(obj.symbol_key, "valve")
        tag = "PipingComponent"
    elif obj.kind == "instrument":
        component_class, uri = "ProcessInstrumentationFunction", "http://sandbox.dexpi.org/rdl/ProcessInstrumentationFunction"
        tag = "ProcessInstrumentationFunction"
    elif obj.kind == "off_page_connector":
        component_class, uri = "OffPageConnector", "http://sandbox.dexpi.org/rdl/OffPageConnector"
        tag = "OffPageConnector"
    else:
        component_class, uri, _ = component_for(obj.symbol_key, obj.kind)
        tag = "Equipment"
    element = ET.Element(tag)
    _attrs(
        element,
        {
            "ComponentName": obj.name or obj.tag or obj.engineering_id,
            "ID": obj.engineering_id,
            "TagName": obj.tag,
            "ComponentClass": component_class,
            "ComponentClassURI": uri,
        },
    )
    _generic_attributes(
        element,
        {
            "AgentcadSymbolKey": obj.symbol_key,
            "AgentcadEngineeringKind": obj.kind,
            "AgentcadMeasurement": obj.properties.get("measurement", ""),
            "AgentcadInstrumentType": obj.properties.get("instrument_type", ""),
        },
    )
    return element


def export_dexpi_xml(document: Document, registry: SymbolRegistry) -> bytes:
    graph = build_engineering_graph(document, registry)
    root = ET.Element("PlantModel")
    info = ET.SubElement(root, "PlantInformation")
    _attrs(
        info,
        {
            "SchemaVersion": "4.1.0",
            "OriginatingSystem": "P&ID-Agent",
            "Is3D": "no",
            "Units": "Metre",
            "Discipline": "PID",
        },
    )
    _generic_attributes(
        info,
        {
            "AgentcadDocumentId": document.id,
            "AgentcadRevision": document.revision,
            "AgentcadContentHash": graph.content_hash,
            "AgentcadExportVersion": DEXPI_EXPORT_VERSION,
        },
    )
    ET.SubElement(
        root,
        "Drawing",
        {"Name": document.name, "Type": "PID", "Size": "A3"},
    )
    for obj in sorted(
        (obj for obj in graph.objects if obj.kind in {"equipment", "valve", "instrument", "off_page_connector"}),
        key=lambda item: (item.kind, item.engineering_id),
    ):
        root.append(_object_element(obj))
    systems: dict[str, ET.Element] = {}
    for line in sorted((obj for obj in graph.objects if obj.kind == "line"), key=lambda item: item.engineering_id):
        system = ET.SubElement(
            root,
            "PipingNetworkSystem",
            {
                "ID": line.engineering_id,
                "TagName": line.tag,
                "ComponentClass": "PipingNetworkSystem",
                "ComponentClassURI": "http://data.posccaesar.org/rdl/PipingNetworkSystem",
            },
        )
        _generic_attributes(system, {"AgentcadLineNumber": line.tag})
        systems[line.engineering_id] = system
    for edge in sorted((edge for edge in graph.edges if edge.edge_class == "process"), key=lambda item: item.connector_id):
        segment = ET.SubElement(
            systems[edge.pipeline_engineering_id],
            "PipingNetworkSegment",
            {
                "ID": edge.connector_id,
                "ComponentClass": "PipingNetworkSegment",
                "ComponentClassURI": "http://data.posccaesar.org/rdl/PipingNetworkSegment",
            },
        )
        _generic_attributes(
            segment,
            {
                "AgentcadPipelineId": edge.pipeline_engineering_id,
                "AgentcadSourceObjectId": edge.source_engineering_id,
                "AgentcadSourcePortId": edge.source_port_id,
                "AgentcadTargetObjectId": edge.target_engineering_id,
                "AgentcadSourceTag": source_graph_tag(graph, edge.source_engineering_id),
                "AgentcadTargetTag": source_graph_tag(graph, edge.target_engineering_id),
                "AgentcadTargetPortId": edge.target_port_id,
                "AgentcadFlowDirection": edge.flow_direction,
                "AgentcadMedium": edge.medium,
            },
        )
        points = ET.SubElement(segment, "ConnectionPoints", {"NumPoints": "2"})
        ET.SubElement(
            points,
            "Connection",
            {"FromID": edge.source_engineering_id, "ToID": edge.target_engineering_id},
        )
    for signal_id in sorted(graph.signals):
        ET.SubElement(
            root,
            "SignalConveyingFunction",
            {
                "ID": signal_id,
                "ComponentClass": "SignalConveyingFunction",
                "ComponentClassURI": "http://sandbox.dexpi.org/rdl/SignalConveyingFunction",
            },
        )
    ET.indent(root, space="  ")
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8") + b"\n"


def source_graph_tag(graph: EngineeringGraph, engineering_id: str) -> str:
    obj = graph.object(engineering_id)
    return obj.tag if obj is not None else ""


def _generic_values(element: ET.Element) -> dict[str, str]:
    return {
        item.get("Name", ""): item.get("Value", "")
        for item in element.findall("./GenericAttributes/GenericAttribute")
    }


def verify_dexpi_xml(xml_bytes: bytes, source_graph: EngineeringGraph) -> dict[str, Any]:
    from .m6_dexpi_adapter import DexpiImportError, parse_dexpi_xml

    root = parse_dexpi_xml(xml_bytes)

    def fail(message: str) -> None:
        raise DexpiImportError(message, code="dexpi_verification_failed")

    objects = {}
    for element in root.iter():
        if element.tag not in {"Equipment", "PipingComponent", "ProcessInstrumentationFunction", "OffPageConnector"}:
            continue
        objects[element.get("ID", "")] = element
    expected_objects = {
        obj.engineering_id: obj
        for obj in source_graph.objects
        if obj.kind in {"equipment", "valve", "instrument", "off_page_connector"}
    }
    if set(objects) != set(expected_objects):
        fail(
            "DEXPI object mismatch: "
            f"unexpected={sorted(set(objects) - set(expected_objects))}, "
            f"missing={sorted(set(expected_objects) - set(objects))}"
        )
    for object_id, obj in expected_objects.items():
        if objects[object_id].get("TagName", "") != obj.tag:
            fail(f"DEXPI tag mismatch for {object_id}")
        if _generic_values(objects[object_id]).get("AgentcadSymbolKey") != obj.symbol_key:
            fail(f"DEXPI symbol mismatch for {object_id}")
    segments = {
        element.get("ID", ""): _generic_values(element)
        for element in root.iter("PipingNetworkSegment")
    }
    expected_edges = {edge.connector_id: edge for edge in source_graph.edges if edge.edge_class == "process"}
    if set(segments) != set(expected_edges):
        fail("DEXPI piping segment mismatch")
    for connector_id, edge in expected_edges.items():
        values = segments[connector_id]
        expected_values = {
            "AgentcadSourceObjectId": edge.source_engineering_id,
            "AgentcadTargetObjectId": edge.target_engineering_id,
            "AgentcadSourcePortId": edge.source_port_id,
            "AgentcadTargetPortId": edge.target_port_id,
        }
        if any(values.get(name) != value for name, value in expected_values.items()):
            fail(f"DEXPI endpoint mismatch for {connector_id}")
    return {
        "verified": True,
        "object_count": len(objects),
        "edge_count": len(segments),
        "sha256": hashlib.sha256(xml_bytes).hexdigest(),
    }


__all__ = ["DEXPI_EXPORT_VERSION", "export_dexpi_xml", "verify_dexpi_xml"]
