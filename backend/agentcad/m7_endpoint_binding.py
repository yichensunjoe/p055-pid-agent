"""M7-2 phase 2B step 3: which port each connection endpoint actually lands on.

Routing needs two anchors per connection, and a connection may name its ports or leave them
blank. The tempting shortcut is to let the router work that out as it goes -- pick something
plausible, keep moving -- and that is exactly the kind of quiet decision this milestone exists to
remove. So bindings are resolved *before* routing, into an immutable result, and the router
consumes bindings rather than ports:

    every connection endpoint -> exactly one resolved binding

Three rules, each with a stated refusal:

* **An explicit port must exist on the frozen symbol.** A port id the symbol does not define is a
  reference to geometry that is not there, and ``port_not_found`` says so instead of drawing a
  route from a guessed anchor.
* **An explicit port must point the way the connection runs.** A source endpoint on an input-only
  port is ``port_direction_mismatch``; it is not silently replaced by the nearest output.
* **An omitted port may be inferred only from a unique derivation.** One compatible candidate is
  unique; two omitted ordinary-process endpoints on one node may also have a unique optimal joint
  allocation. Zero is ``no_compatible_port`` and an unresolved remainder is
  ``ambiguous_port_binding`` with the candidates named. "Sort them and take the first" is rejected:
  on a three-way valve it would quietly pick one of three, an arbitrary choice dressed as a rule.

A bidirectional port satisfies either role: a symbol that can flow both ways is not thereby
unusable, and refusing it would push the caller towards a worse symbol rather than a better
binding.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .m7_layout_contract import (
    EXPLICIT_PORT_BINDING_MUST_BE_DIRECTION_COMPATIBLE,
    PORT_BINDING_CODES,
    PORT_BINDING_RESOLUTIONS,
    PORT_ROLE_COMPATIBLE_DIRECTIONS,
)
from .m7_symbol_geometry import (
    SymbolGeometryError,
    SymbolGeometryFact,
    SymbolGeometrySnapshot,
    declared_symbol_key,
    require_node_symbol,
)


class PortBindingError(SymbolGeometryError):
    """An endpoint whose port cannot be resolved to exactly one real port.

    ``record`` is the machine-readable M7-Q2 receipt for the ambiguity family of
    refusals; the human-facing ``code``/``message`` stay exactly what they were, so
    existing callers and tests see unchanged behaviour.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        connection_id: str = "",
        role: str = "",
        candidates: tuple[str, ...] = (),
        record: Any = None,
    ) -> None:
        if code not in PORT_BINDING_CODES:
            raise AssertionError(
                f"{code!r} is not a declared port binding code {list(PORT_BINDING_CODES)}"
            )
        self.code = code
        self.connection_id = connection_id
        self.role = role
        self.candidates = candidates
        self.record = record

        rendered = message
        if candidates:
            rendered = f"{message} (candidates: {list(candidates)})"
        super().__init__(rendered)


@dataclass(frozen=True)
class ResolvedEndpointBinding:
    """One endpoint's port, resolved once and then only read.

    ``resolution`` records *how* it was resolved, because "the model said so" and "the symbol
    admitted only one answer" are different facts about the drawing even when the port id is the
    same.
    """

    connection_id: str
    role: str
    node_id: str
    symbol_key: str
    port_id: str
    direction: str
    medium: str
    resolution: str = "explicit"
    node_kind: str = ""

    def __post_init__(self) -> None:
        if self.role not in {"source", "target"}:
            raise AssertionError(f"{self.role!r} is not a connection endpoint role")
        if self.resolution not in PORT_BINDING_RESOLUTIONS:
            raise AssertionError(
                f"{self.resolution!r} is not a declared resolution {list(PORT_BINDING_RESOLUTIONS)}"
            )

    @property
    def key(self) -> tuple[str, str]:
        return (self.connection_id, self.role)

    def to_projection(self) -> dict[str, Any]:
        return {
            "connection_id": self.connection_id,
            "role": self.role,
            "node_id": self.node_id,
            "symbol_key": self.symbol_key,
            "port_id": self.port_id,
            "direction": self.direction,
            "medium": self.medium,
            "resolution": self.resolution,
            "node_kind": self.node_kind,
        }


def compatible_directions(role: str) -> tuple[str, ...]:
    """The port directions an endpoint of this role may use, read from the contract."""

    for declared_role, directions in PORT_ROLE_COMPATIBLE_DIRECTIONS:
        if declared_role == role:
            return tuple(directions)
    raise PortBindingError(
        "no_compatible_port",
        f"{role!r} is not a declared endpoint role, so no port direction can be "
        "considered compatible",
        role=role,
    )


def bind_endpoint(
    *,
    connection_id: str,
    role: str,
    node_id: str,
    fact: SymbolGeometryFact,
    declared_port_id: str,
    node_kind: str = "",
    port_selector_raw: str = "",
) -> ResolvedEndpointBinding:
    """The port one endpoint uses, or the refusal that names what is wrong with the reference.

    ``port_selector_raw`` is the M7-Q2 selector phrase from the sentence (「V-101 的顶部
    管口」). It is parsed by code into conjunctive predicates over the frozen port facts;
    exactly one surviving candidate binds, zero and many are reported -- never a default.
    """

    allowed = compatible_directions(role)
    declared = (declared_port_id or "").strip()

    if declared:
        port = fact.port(declared)
        if port is None:
            raise PortBindingError(
                "port_not_found",
                f"connection {connection_id!r} {role} names port {declared!r}, which symbol "
                f"{fact.symbol_key!r} does not define (it defines "
                f"{[candidate.port_id for candidate in fact.ports]})",
                connection_id=connection_id,
                role=role,
            )
        if EXPLICIT_PORT_BINDING_MUST_BE_DIRECTION_COMPATIBLE and port.direction not in allowed:
            raise PortBindingError(
                "port_direction_mismatch",
                f"connection {connection_id!r} {role} names port {declared!r} on symbol "
                f"{fact.symbol_key!r}, whose direction is {port.direction!r}; a {role} endpoint "
                f"may use {list(allowed)}",
                connection_id=connection_id,
                role=role,
            )
        # Q2R3-B2 medium boundary: a process connection endpoint may use any
        # non-instrument port (the catalogue's medium vocabulary also carries gas,
        # utility, drain, vent, relief and the like). Declaring an instrument tap port
        # by id does not bypass the boundary -- eligibility is direction compatible
        # AND not instrument-medium.
        if port.medium == "instrument":
            raise PortBindingError(
                "port_medium_mismatch",
                f"connection {connection_id!r} {role} names port {declared!r} on symbol "
                f"{fact.symbol_key!r}, whose medium is {port.medium!r}; a process connection "
                "endpoint may not use instrument-medium tap ports",
                connection_id=connection_id,
                role=role,
            )
        return ResolvedEndpointBinding(
            connection_id=connection_id,
            role=role,
            node_id=node_id,
            symbol_key=fact.symbol_key,
            port_id=port.port_id,
            direction=port.direction,
            medium=port.medium,
            resolution="explicit",
            node_kind=node_kind,
        )

    candidates = tuple(
        port.port_id
        for port in fact.ports
        if port.direction in allowed and port.medium != "instrument"
    )
    from .m7_port_selectors import (
        REASON_MISSING_SELECTOR,
        REASON_NO_MATCH,
        REASON_STILL_AMBIGUOUS,
        PortAmbiguityRecord,
        candidate_hints,
        parse_selector,
        resolve_with_selector,
    )

    parsed = parse_selector(port_selector_raw)
    if parsed is not None:
        surviving, hints = resolve_with_selector(
            ports=fact.ports,
            allowed_directions=allowed,
            selector=parsed,
            width=fact.intrinsic_width,
            height=fact.intrinsic_height,
        )
        if len(surviving) == 1:
            port = surviving[0]
            return ResolvedEndpointBinding(
                connection_id=connection_id,
                role=role,
                node_id=node_id,
                symbol_key=fact.symbol_key,
                port_id=port.port_id,
                direction=port.direction,
                medium=port.medium,
                resolution="selected",
                node_kind=node_kind,
            )
        reason = REASON_NO_MATCH if not surviving else REASON_STILL_AMBIGUOUS
        raise PortBindingError(
            "port_ambiguity",
            f"connection {connection_id!r} {role}: selector "
            f"{port_selector_raw!r} on symbol {fact.symbol_key!r} "
            + ("matched no compatible port" if not surviving else f"still matches {len(surviving)} ports"),
            connection_id=connection_id,
            role=role,
            candidates=tuple(port.port_id for port in surviving),
            record=PortAmbiguityRecord(
                reason=reason,
                source_requirement="",
                role=role,
                element_tag="",
                symbol_key=fact.symbol_key,
                selector=parsed,
                candidates=hints,
            ),
        )
    if not candidates:
        raise PortBindingError(
            "no_compatible_port",
            f"connection {connection_id!r} {role} names no port, and symbol "
            f"{fact.symbol_key!r} has no port whose direction is in {list(allowed)}",
            connection_id=connection_id,
            role=role,
        )
    if len(candidates) > 1:
        # No selector in the sentence: the frozen hard refusal, byte-identical in
        # code and message -- with the machine-readable receipt attached alongside.
        raise PortBindingError(
            "ambiguous_port_binding",
            f"connection {connection_id!r} {role} names no port, and symbol "
            f"{fact.symbol_key!r} offers {len(candidates)} compatible ports; a unique inference "
            "is a derivation and this is not one",
            connection_id=connection_id,
            role=role,
            candidates=candidates,
            record=PortAmbiguityRecord(
                reason=REASON_MISSING_SELECTOR,
                source_requirement="",
                role=role,
                element_tag="",
                symbol_key=fact.symbol_key,
                selector=None,
                candidates=candidate_hints(
                    ports=tuple(
                        port
                        for port in fact.ports
                        if port.direction in allowed and port.medium != "instrument"
                    ),
                    width=fact.intrinsic_width,
                    height=fact.intrinsic_height,
                ),
            ),
        )
    port = fact.port(candidates[0])
    assert port is not None  # the candidate came from this fact
    return ResolvedEndpointBinding(
        connection_id=connection_id,
        role=role,
        node_id=node_id,
        symbol_key=fact.symbol_key,
        port_id=port.port_id,
        direction=port.direction,
        medium=port.medium,
        resolution="inferred_unique",
        node_kind=node_kind,
    )


def _resolve_unique_joint_pair(
    pending: tuple[tuple[str, str, str, PortBindingError], ...],
    *,
    facts: dict[str, SymbolGeometryFact],
    nodes_by_id: dict[str, Any],
    connections_by_id: dict[str, Any],
) -> tuple[ResolvedEndpointBinding, ...]:
    """Resolve two omitted process endpoints only when their joint optimum is unique.

    Ordinary process media and directional ports cost less than special-service or
    bidirectional ports, and one port cannot serve both candidate endpoints. Other media,
    a tie, a larger unresolved group, or a lone ambiguous endpoint keeps the original refusal.
    """
    first_error = pending[0][3]
    media = {
        str(getattr(connections_by_id[item[0]], "medium", "") or "process")
        .strip()
        .casefold()
        .replace("-", "_")
        for item in pending
    }
    if len(pending) != 2 or not media <= {"", "process"}:
        raise first_error
    allocations: list[tuple[int, str, str]] = []
    first, second = pending
    for first_port_id in first[3].candidates:
        for second_port_id in second[3].candidates:
            if first_port_id == second_port_id:
                continue
            first_port = facts[first[2]].port(first_port_id)
            second_port = facts[second[2]].port(second_port_id)
            assert first_port is not None and second_port is not None
            cost = (
                int(first_port.medium != "process")
                + int(second_port.medium != "process")
                + int(first_port.direction == "bidirectional")
                + int(second_port.direction == "bidirectional")
            )
            allocations.append((cost, first_port_id, second_port_id))
    if not allocations:
        raise first_error
    best_cost = min(allocation[0] for allocation in allocations)
    best = [allocation for allocation in allocations if allocation[0] == best_cost]
    if len(best) != 1:
        raise first_error
    _, first_port_id, second_port_id = best[0]
    resolved: list[ResolvedEndpointBinding] = []
    for (connection_id, role, node_id, _error), port_id in zip(
        pending, (first_port_id, second_port_id), strict=True
    ):
        fact = facts[node_id]
        port = fact.port(port_id)
        assert port is not None
        resolved.append(
            ResolvedEndpointBinding(
                connection_id=connection_id,
                role=role,
                node_id=node_id,
                symbol_key=fact.symbol_key,
                port_id=port.port_id,
                direction=port.direction,
                medium=port.medium,
                resolution="inferred_unique",
                node_kind=nodes_by_id[node_id].kind,
            )
        )
    return tuple(resolved)


def resolve_endpoint_bindings(
    *,
    connections: Any,
    nodes: Any,
    snapshot: SymbolGeometrySnapshot,
    port_selectors: dict[tuple[str, str], str] | None = None,
) -> tuple[ResolvedEndpointBinding, ...]:
    """One binding per connection endpoint, sorted so the result is a canonical sequence.

    ``connections`` are the plan's connections and ``nodes`` its nodes; both are read for their
    identities, and the symbol geometry comes from the snapshot rather than from the registry --
    a binding that consulted the live catalogue could disagree with the digest that claims to
    describe the drawing.
    """

    nodes_by_id = {node.engineering_id: node for node in nodes}
    facts: dict[str, SymbolGeometryFact] = {}
    for node in nodes:
        facts[node.engineering_id] = require_node_symbol(node, snapshot)

    bindings: list[ResolvedEndpointBinding] = []
    pending: list[tuple[str, str, str, PortBindingError]] = []
    connections_by_id = {connection.connection_id: connection for connection in connections}
    for connection in connections:
        for role, node_field, port_field in (
            ("source", "source_engineering_id", "source_port_id"),
            ("target", "target_engineering_id", "target_port_id"),
        ):
            node_id = getattr(connection, node_field)
            node = nodes_by_id.get(node_id)
            if node is None:
                raise PortBindingError(
                    "port_not_found",
                    f"connection {connection.connection_id!r} {role} names node {node_id!r}, "
                    "which the plan does not place: a route to nowhere is not a route",
                    connection_id=connection.connection_id,
                    role=role,
                )
            try:
                binding = bind_endpoint(
                    connection_id=connection.connection_id,
                    role=role,
                    node_id=node_id,
                    fact=facts[node_id],
                    declared_port_id=str(getattr(connection, port_field) or ""),
                    node_kind=node.kind,
                    port_selector_raw=str(
                        (port_selectors or {}).get((connection.connection_id, role), "")
                    ),
                )
            except PortBindingError as exc:
                if exc.code != "ambiguous_port_binding" or exc.record is None:
                    raise
                pending.append((connection.connection_id, role, node_id, exc))
            else:
                bindings.append(binding)

    pending_by_node: dict[str, list[tuple[str, str, str, PortBindingError]]] = {}
    for item in pending:
        pending_by_node.setdefault(item[2], []).append(item)
    for node_id in sorted(pending_by_node):
        group = tuple(pending_by_node[node_id])
        bindings.extend(
            _resolve_unique_joint_pair(
                group,
                facts=facts,
                nodes_by_id=nodes_by_id,
                connections_by_id=connections_by_id,
            )
        )
    return tuple(sorted(bindings, key=lambda binding: binding.key))


def binding_index(
    bindings: tuple[ResolvedEndpointBinding, ...],
) -> dict[tuple[str, str], ResolvedEndpointBinding]:
    return {binding.key: binding for binding in bindings}


def symbol_key_of(node: Any) -> str:
    """Re-exported for callers that want the declaration rule without importing two modules."""

    return declared_symbol_key(node)
