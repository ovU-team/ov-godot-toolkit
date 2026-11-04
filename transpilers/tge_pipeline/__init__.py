"""Deterministic, source-linked TGE conversion planning primitives."""

from .manifest import build_manifest, canonical_source_root, hash_source_root
from .inventory import build_inventory
from .graph import build_dependency_graph
from .ir import build_ir
from .pipeline import build_pipeline

__all__ = [
    "build_manifest",
    "canonical_source_root",
    "hash_source_root",
    "build_inventory",
    "build_dependency_graph",
    "build_ir",
    "build_pipeline",
]
