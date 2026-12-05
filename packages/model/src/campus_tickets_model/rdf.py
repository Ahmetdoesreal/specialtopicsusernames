"""RDFLib helpers: JSON-LD records <-> RDF graphs (MODEL-02).

Records reference the shared context by URL (``CONTEXT_URL``). That URL is not
hosted: it is always resolved to the packaged context, and any other remote
context is rejected, so parsing never touches the network.
"""

from __future__ import annotations

import copy
import json
from typing import Any

from rdflib import Graph, Namespace
from rdflib.namespace import XSD

from campus_tickets_model.jsonld import CONTEXT_URL, load_context

SCHEMA = Namespace("https://schema.org/")
CT = Namespace("https://campus-tickets.example/ns#")

JsonLd = dict[str, Any] | list[Any]


class RemoteContextError(ValueError):
    """A record referenced a JSON-LD context other than the shared one."""


def new_graph() -> Graph:
    """Empty graph with only the project prefixes bound (schema, ct, xsd)."""
    graph = Graph(bind_namespaces="none")
    graph.bind("schema", SCHEMA)
    graph.bind("ct", CT)
    graph.bind("xsd", XSD)
    return graph


def _resolve_context(value: Any) -> Any:
    if value == CONTEXT_URL:
        return load_context()["@context"]
    if isinstance(value, list):
        return [_resolve_context(item) for item in value]
    if isinstance(value, dict) or value is None:
        return value
    raise RemoteContextError(f"only {CONTEXT_URL} may be referenced, got {value!r}")


def _inline_contexts(value: Any) -> Any:
    """Replace every @context reference (at any depth) with the local document."""
    if isinstance(value, list):
        return [_inline_contexts(item) for item in value]
    if isinstance(value, dict):
        return {
            key: _resolve_context(item) if key == "@context" else _inline_contexts(item)
            for key, item in value.items()
        }
    return value


def jsonld_to_graph(document: JsonLd, graph: Graph | None = None) -> Graph:
    """Parse a JSON-LD record (or list of records) into ``graph`` (new if omitted)."""
    target = graph if graph is not None else new_graph()
    inlined = _inline_contexts(copy.deepcopy(document))
    target.parse(data=json.dumps(inlined), format="json-ld")
    return target


# --- Serialization -----------------------------------------------------------

FORMATS = ("json-ld", "turtle", "nt")
MEDIA_TYPES = {
    "application/ld+json": "json-ld",
    "text/turtle": "turtle",
    "application/n-triples": "nt",
}
_RDFLIB_FORMAT = {"json-ld": "json-ld", "turtle": "turtle", "nt": "nt11"}


def _check_format(fmt: str) -> str:
    if fmt not in FORMATS:
        raise ValueError(f"unsupported format {fmt!r}; expected one of {FORMATS}")
    return fmt


def _integer_terms() -> set[str]:
    context = load_context()["@context"]
    return {
        term
        for term, definition in context.items()
        if isinstance(definition, dict) and definition.get("@type") == "xsd:integer"
    }


def _native_integers(node: dict[str, Any], integer_terms: set[str]) -> dict[str, Any]:
    # rdflib compacts coerced integers to strings ("300"); JSON numbers read better
    # and expand to the same "300"^^xsd:integer literal.
    return {
        key: int(value) if key in integer_terms and isinstance(value, str) else value
        for key, value in node.items()
    }


def graph_to_jsonld(graph: Graph) -> dict[str, Any]:
    """Compact ``graph`` with the shared context; nodes sorted by id for stable output."""
    context = load_context()["@context"]
    compacted = json.loads(graph.serialize(format="json-ld", context=context, auto_compact=True))
    compacted.pop("@context", None)
    nodes = compacted.pop("@graph", None)
    if nodes is None:
        nodes = [compacted] if compacted else []
    integer_terms = _integer_terms()
    nodes = sorted(
        (_native_integers(node, integer_terms) for node in nodes),
        key=lambda node: node.get("id", ""),
    )
    if len(nodes) == 1:
        return {"@context": CONTEXT_URL, **nodes[0]}
    return {"@context": CONTEXT_URL, "@graph": nodes}


def serialize(graph: Graph, fmt: str = "turtle") -> str:
    """Serialize ``graph`` deterministically as ``json-ld``, ``turtle`` or ``nt``."""
    fmt = _check_format(fmt)
    if fmt == "json-ld":
        return json.dumps(graph_to_jsonld(graph), indent=2, ensure_ascii=False) + "\n"
    text = graph.serialize(format=_RDFLIB_FORMAT[fmt])
    if fmt == "nt":
        lines = sorted(line for line in text.splitlines() if line.strip())
        return "\n".join(lines) + ("\n" if lines else "")
    return text


def parse(data: str, fmt: str = "turtle", graph: Graph | None = None) -> Graph:
    """Parse ``data`` in ``json-ld``, ``turtle`` or ``nt`` into a graph."""
    fmt = _check_format(fmt)
    if fmt == "json-ld":
        return jsonld_to_graph(json.loads(data), graph)
    target = graph if graph is not None else new_graph()
    target.parse(data=data, format=_RDFLIB_FORMAT[fmt])
    return target
