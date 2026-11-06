"""Lossless mission semantics and a bounded, inert builder-datablock closure.

The legacy record's numeric convenience values stay compatible. This sidecar
uses literal assignment text instead: names, patterns and script arguments never
pass through numeric inference. No expression or recovered script is executed.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter, deque
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any

from converters.packages.sli005_world_packages import _tokenize, _unquote, _TOKEN_RE

SCHEMA = "ovu.world-semantics.v1"
# The recovered builder include profile, not a recursive search through stale
# aggregate/backup datablock dumps. Each selected declaration retains its file.
BUILDER_PROVIDERS = (
    "common/audio.cs", "server/scripts/environment.cs",
    "server/scripts/playerData.cs", "server/scripts/pet.cs",
    "server/scripts/vehicles.cs", "server/datablocks/particle_objects.cs",
    "server/datablocks/light_objects.cs", "server/datablocks/interactiveObjects.builder.cs",
    "server/scripts/homePoint.cs", "server/scripts/homeArea.cs",
    "server/scripts/triggers.cs", "server/scripts/mounting.cs",
    "server/datablocks/tool_objects.cs", "server/datablocks/pet_objects.cs",
    "server/datablocks/travelmount_objects.cs", "server/datablocks/npc_objects.cs",
)
REFERENCE_FIELDS = {"datablock", "emitter", "particleemitter", "particles", "debris",
                    "explosion", "underwaterexplosion", "description", "soundprofile"}
DB_NAME = re.compile(r"DB_\d+", re.IGNORECASE)


def canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                       separators=(",", ":")) + "\n").encode()


def raw_fields(assignments: list[dict[str, Any]]) -> dict[str, str]:
    """Case-insensitive last-assignment lookup; preserve values as source strings.

    Use ordered_assignments for original key spelling/order and raw quotes.
    Expression text is retained as text; it is never evaluated as a value.
    """
    return {a["property"].casefold(): _unquote(a["raw_value"].strip()) for a in assignments}


class DatablockIndex:
    """Index literal declarations in an explicit source profile without execution.

    Inheritance is expanded only when its parent resolves unambiguously. Missing,
    duplicate and cyclic definitions remain diagnostics instead of guessed data.
    Byte spans refer to original UTF-8 bytes, including CRLF and non-ASCII text.
    """

    def __init__(self, root: Path, providers: tuple[str, ...] = BUILDER_PROVIDERS):
        self.root = root.resolve()
        self.definitions: dict[str, list[dict[str, Any]]] = {}
        self.sources: list[dict[str, Any]] = []
        for relative in providers:
            path = (self.root / relative).resolve()
            if not path.is_relative_to(self.root):
                raise ValueError("SEM-provider-outside-root")
            if path.is_file():
                self._index(path, relative)

    def _index(self, path: Path, relative: str) -> None:
        data = path.read_bytes()
        text = data.decode("utf-8")
        digest = hashlib.sha256(data).hexdigest()
        self.sources.append({"file": relative, "sha256": digest, "bytes": len(data)})
        lines = [i for i, char in enumerate(text) if char == "\n"]
        byte_offsets = None
        if not text.isascii():
            byte_offsets = [0]
            for char in text:
                byte_offsets.append(byte_offsets[-1] + len(char.encode("utf-8")))
        def byte(at: int) -> int:
            return byte_offsets[at] if byte_offsets is not None else at
        # Stream the lexer once to index declarations. Only reachable declarations
        # are tokenized into assignment objects; builder files contain thousands
        # of unused furniture definitions. Strings/comments cannot introduce braces.
        stream = (m for m in _TOKEN_RE.finditer(text)
                  if m.lastgroup not in {"ws", "linecomment", "blockcomment"})
        for start in stream:
            if start.group() not in ("datablock", "new"):
                continue
            header = []
            for token in stream:
                header.append(token)
                if token.group() in ("{", ";") or len(header) > 12:
                    break
            values = [m.group() for m in header]
            if len(values) < 5 or values[1] != "(" or values[-2:] != [")", "{"]:
                continue
            if start.group() == "new" and values[0] != "AudioDescription":
                continue
            depth, end = 1, None
            for token in stream:
                if token.lastgroup == "symbol":
                    depth += (token.group() == "{") - (token.group() == "}")
                if depth == 0:
                    end = token.end()
                    # Include the semicolon in the original byte span when present.
                    k = end
                    while k < len(text) and text[k].isspace():
                        k += 1
                    if k < len(text) and text[k] == ";":
                        end = k + 1
                    break
            name = _unquote(values[2])
            parent = None
            errors = []
            if ":" in name:
                # The Torque identifier lexer includes ':', so compact inheritance
                # headers need splitting before case-insensitive name indexing.
                pieces = name.split(":")
                if len(pieces) == 2 and all(pieces) and len(values) == 5:
                    name, parent = pieces
                else:
                    errors.append("SEM-datablock-header")
            if len(values) != 5:
                # ':' is a lexer gap for spaced Torque inheritance headers. Slice
                # the original header rather than altering source byte offsets.
                tail = text[header[2].end():header[-2].start()].strip()
                if tail.startswith(":") and len(tail[1:].split()) == 1:
                    parent = _unquote(tail[1:].strip())
                else:
                    errors.append("SEM-datablock-header")
            if end is None:
                end = len(text)
                errors.append("SEM-datablock-unclosed")
            lo, hi = byte(start.start()), byte(end)
            row = {"name": name, "class": values[0], "parent": parent, "source_file": relative,
                   "source_hash": digest, "source_span": {"start_offset": lo, "end_offset": hi,
                   "start_line": bisect_right(lines, start.start() - 1) + 1,
                   "end_line": bisect_right(lines, end - 1) + 1,
                   "sha256": hashlib.sha256(data[lo:hi]).hexdigest()},
                   "diagnostics": [{"level": "error", "code": code} for code in errors],
                   "_body": text[header[-1].end():token.start()] if depth == 0 else "",
                   "_body_char_start": header[-1].end(), "_text": text,
                   "_byte_offsets": byte_offsets, "_lines": lines}
            self.definitions.setdefault(name.casefold(), []).append(row)

    @staticmethod
    def _materialize(original: dict[str, Any]) -> dict[str, Any]:
        row = {k: v for k, v in original.items() if not k.startswith("_")}
        row["diagnostics"] = list(row["diagnostics"])
        tokens = _tokenize(original["_body"])
        j, assignments = 0, []
        def byte(at: int) -> int:
            offsets = original["_byte_offsets"]
            return offsets[at] if offsets is not None else at
        while j < len(tokens):
            key = tokens[j]
            prop = key.value
            j += 1
            if j < len(tokens) and tokens[j].value == "[":
                if j + 2 >= len(tokens) or tokens[j + 2].value != "]":
                    row["diagnostics"].append({"level": "error", "code": "SEM-datablock-index"})
                    break
                prop += "[" + _unquote(tokens[j + 1].value) + "]"
                j += 3
            if j >= len(tokens) or tokens[j].value != "=":
                row["diagnostics"].append({"level": "error", "code": "SEM-datablock-assignment"})
                break
            j += 1
            values = []
            while j < len(tokens) and tokens[j].value != ";":
                values.append(tokens[j])
                j += 1
            if j >= len(tokens) or not values:
                row["diagnostics"].append({"level": "error", "code": "SEM-datablock-value"})
                break
            start = original["_body_char_start"] + values[0].start
            end = original["_body_char_start"] + tokens[j].start
            raw = original["_text"][start:end].strip()
            literal = len(values) == 1 and values[0].kind in ("string", "ident") and not values[0].value.startswith(("$", "%"))
            if not literal:
                row["diagnostics"].append({"level": "error", "code": "SEM-datablock-expression"})
            line = bisect_right(original["_lines"], original["_body_char_start"] + key.start - 1) + 1
            assignments.append({"property": prop, "raw_value": raw, "line": line,
                                "literal": literal, "value_byte_start": byte(start), "value_byte_end": byte(end)})
            j += 1
        row["ordered_assignments"] = assignments
        row["fields"] = raw_fields(assignments)
        return row

    def closure(self, roots: set[str]) -> dict[str, Any]:
        pending = deque(sorted(roots, key=str.casefold))
        selected: dict[str, dict[str, Any]] = {}
        diagnostics = []
        def expand(name: str, stack: tuple[str, ...] = ()) -> dict[str, Any] | None:
            key = name.casefold()
            if key in stack:
                diagnostics.append({"level": "error", "code": "SEM-datablock-cycle", "name": name})
                return None
            candidates = self.definitions.get(key, [])
            if len(candidates) != 1:
                diagnostics.append({"level": "error", "code": "SEM-datablock-missing" if not candidates else "SEM-datablock-ambiguous", "name": name})
                return None
            row = self._materialize(candidates[0])
            fields, origins = {}, {}
            if row["parent"]:
                parent = expand(row["parent"], (*stack, key))
                if parent is None:
                    return None
                row["diagnostics"].extend(parent["diagnostics"])
                fields.update(parent["effective_fields"])
                origins.update(parent["field_origins"])
                pending.append(row["parent"])
            fields.update(row["fields"])
            origins.update({k: row["name"] for k in row["fields"]})
            row.update(effective_fields=fields, field_origins=origins)
            return row
        seen = set()
        while pending:
            name = pending.popleft()
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            row = expand(name)
            if row is None:
                continue
            selected[key] = row
            diagnostics.extend({**d, "name": row["name"], "source_file": row["source_file"], "source_span": row["source_span"]} for d in row["diagnostics"])
            references = self.references(row["effective_fields"]) if not row["diagnostics"] else set()
            row["references"] = sorted(references, key=str.casefold)
            pending.extend(row["references"])
        return {"roots": sorted(roots, key=str.casefold), "datablocks": [selected[k] for k in sorted(selected)],
                "sources": self.sources, "diagnostics": diagnostics}

    def references(self, fields: dict[str, str]) -> set[str]:
        return {word for field, value in fields.items() for word in value.split()
                if DB_NAME.fullmatch(word) or (field in REFERENCE_FIELDS and word and word != "0")}


def _asset_dependencies(root: Path | None, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    refs = {value for row in records for value in row.get("effective_fields", row.get("fields", {})).values()
            if value.startswith(("~/", "onverse/")) and " " not in value}
    result = []
    for reference in sorted(refs):
        rel = reference[2:] if reference.startswith("~/") else reference[len("onverse/"):]
        candidate = (root / rel).resolve() if root is not None else None
        status = "unresolved"
        digest = None
        resolved_file = None
        if candidate is not None:
            if not candidate.is_relative_to(root.resolve()):
                status = "outside_source_root"
            else:
                hits = [candidate] if candidate.is_file() else []
                if not hits and candidate.parent.is_dir():
                    # Bounded bitmap suffix lookup, without changing source names.
                    for ext in (".jpg", ".png", ".gif", ".bmp"):
                        matches = [p.resolve() for p in candidate.parent.iterdir()
                                   if p.name.casefold() == (candidate.name + ext).casefold() and p.is_file()]
                        if matches:
                            hits = matches
                            break
                if len(hits) == 1 and hits[0].is_relative_to(root.resolve()):
                    resolved_file = str(hits[0].relative_to(root.resolve()))
                    status = "present"
                    digest = hashlib.sha256(hits[0].read_bytes()).hexdigest()
                else:
                    status = "ambiguous" if len(hits) > 1 else "missing"
        result.append({"reference": reference, "source_file": rel, "resolved_file": resolved_file,
                       "status": status, "sha256": digest})
    return result


def build_semantics(document: dict[str, Any], root: Path | None,
                    providers: tuple[str, ...] = BUILDER_PROVIDERS) -> dict[str, Any]:
    """Preserve all mission records and resolve only literal datablock dependencies.

    `source_order` and parent/child IDs retain source traversal order, including
    inert containers. Rendering and gameplay remain separate conversion stages.
    """
    records = []
    roots = set()
    for ordinal, record in enumerate(document["records"]):
        assignments = record.get("ordered_assignments", record.get("assignments", []))
        fields = raw_fields(assignments)
        refs = {fields[k] for k in ("datablock", "emitter") if fields.get(k)}
        roots.update(refs)
        records.append({"object_id": record["object_id"], "class": record["class"],
                        "name": record.get("name", ""), "parent_id": record.get("parent_id"),
                        "child_ids": record.get("child_ids", []), "source_order": ordinal,
                        "source_file": record["source_file"], "source_hash": record["source_hash"],
                        "source_span": record["source_span"], "ordered_assignments": assignments,
                        "fields": fields, "datablock_references": sorted(refs, key=str.casefold)})
    closure = DatablockIndex(root, providers).closure(roots) if root is not None else {
        "roots": sorted(roots), "datablocks": [], "sources": [],
        "diagnostics": [{"level": "error", "code": "SEM-datablock-root-unavailable"}] if roots else []}
    diagnostics = list(closure["diagnostics"])
    selected = {d["name"].casefold(): d for d in closure["datablocks"]}
    for row in records:
        if row["class"] == "ClientEditTrigger" and not row["fields"].get("targetclass"):
            diagnostics.append({"level": "info", "code": "SEM-trigger-inert-source", "object_id": row["object_id"], "source_span": row["source_span"]})
    poi_index: dict[str, list[str]] = {}
    names: dict[str, list[str]] = {}
    for row in records:
        name = row["fields"].get("editorname")
        if name:
            names.setdefault(name.casefold(), []).append(row["object_id"])
        poi = row["fields"].get("poiurlname")
        if row["class"] == "ClientEditPoiPoint" and poi:
            poi_index.setdefault(poi.casefold(), []).append(row["object_id"])
    for row in records:
        fields = row["fields"]
        links = []
        if row["class"] == "ClientEditTrigger":
            target_class = fields.get("targetclass", "")
            table = poi_index if target_class == "FuncTeleport" else names if target_class == "FuncTriggerIfPresent" else None
            if table is not None:
                target = fields.get("arg[0]", "")
                candidates = table.get(target.casefold(), [])
                links.append({"field": "arg[0]", "source_value": target, "candidate_ids": candidates,
                              "status": "resolved_identity" if len(candidates) == 1 else "missing_or_ambiguous"})
                if len(candidates) != 1:
                    diagnostics.append({"level": "error", "code": "SEM-target-unresolved", "object_id": row["object_id"], "target": target})
        if row["class"] == "ClientEditGameScriptObject" and fields.get("classname", fields.get("class")) == "FuncMultiToggleScript":
            prefix = fields.get("objectnametotoggle", "")
            exact = [r["object_id"] for r in records if prefix and r["fields"].get("editorname", "").startswith(prefix)]
            folded = [r["object_id"] for r in records if prefix and r["fields"].get("editorname", "").casefold().startswith(prefix.casefold())]
            links.append({"field": "objectnametotoggle", "source_value": prefix, "candidate_ids": exact,
                          "casefold_candidate_ids": folded, "status": "observation_required"})
            if exact != folded:
                diagnostics.append({"level": "warning", "code": "SEM-prefix-case-mismatch", "object_id": row["object_id"]})
            if any(len(fields.get(f"pattern{i}", "")) != len(folded) for i in range(3)):
                diagnostics.append({"level": "warning", "code": "SEM-pattern-target-count", "object_id": row["object_id"], "candidate_count": len(folded)})
        row["links"] = links
    interactive = [r for r in records if r["class"] == "ClientEditInteractiveObject"]
    shapes = {selected[r["fields"]["datablock"].casefold()]["effective_fields"].get("shapefile")
              for r in interactive if r["fields"].get("datablock", "").casefold() in selected}
    shapes.discard(None)
    result = {"schema": SCHEMA, "world_id": document["world_id"], "source": document["source"],
              "records": records, "datablock_closure": closure,
              "asset_dependencies": _asset_dependencies(root, [*records, *closure["datablocks"]]),
              "counts": {"objects": len(records), "by_class": dict(sorted(Counter(r["class"] for r in records).items())),
                         "interactive_placements": len(interactive),
                         "interactive_datablocks": len({r["fields"].get("datablock") for r in interactive}),
                         "interactive_shapes": len(shapes), "datablocks": len(closure["datablocks"])},
              "diagnostics": diagnostics}
    validate_semantics(result)
    validate_schema(result, "world_semantics")
    return result


def validate_semantics(document: dict[str, Any]) -> None:
    """Enforce the cross-record invariants beyond the JSON schema shape."""
    ids = [r["object_id"] for r in document["records"]]
    if len(ids) != len(set(ids)) or document["counts"]["objects"] != len(ids):
        raise ValueError("SEM-object-accounting")
    known = set(ids)
    by_id = {r["object_id"]: r for r in document["records"]}
    for ordinal, row in enumerate(document["records"]):
        if row["source_order"] != ordinal or (row["parent_id"] is not None and row["parent_id"] not in known) or any(c not in known for c in row["child_ids"]):
            raise ValueError("SEM-object-order-or-parent")
        if row["source_hash"] != document["source"]["source_hash"]:
            raise ValueError("SEM-source-identity")
        if any(by_id[c]["parent_id"] != row["object_id"] for c in row["child_ids"]):
            raise ValueError("SEM-child-parent")
        if row["parent_id"] is not None and row["object_id"] not in by_id[row["parent_id"]]["child_ids"]:
            raise ValueError("SEM-parent-child")
        if not all(isinstance(v, str) for v in row["fields"].values()):
            raise ValueError("SEM-raw-string-required")


def validate_schema(document: dict[str, Any], name: str) -> None:
    """Validate the declared schema subset without an optional runtime dependency.

    The two bundled schemas use only these keywords. The regression suite also
    validates real outputs with the independent Draft 2020-12 validator.
    """
    schema = json.loads((Path(__file__).parent / "schemas" / (name + ".schema.json")).read_text())
    types = {"object": dict, "array": list, "string": str, "integer": int,
             "number": (int, float), "null": type(None), "boolean": bool}
    def check(value: Any, rule: dict[str, Any], path: str) -> None:
        kinds = rule.get("type", [])
        kinds = [kinds] if isinstance(kinds, str) else kinds
        if kinds and not any(isinstance(value, types[k]) and not (k in ("number", "integer") and isinstance(value, bool)) for k in kinds):
            raise ValueError(f"SEM-schema-type:{path}")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"SEM-schema-finite:{path}")
        if "const" in rule and value != rule["const"] or "enum" in rule and value not in rule["enum"]:
            raise ValueError(f"SEM-schema-value:{path}")
        if isinstance(value, str) and "pattern" in rule and not re.search(rule["pattern"], value):
            raise ValueError(f"SEM-schema-pattern:{path}")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in rule and value < rule["minimum"] or "exclusiveMinimum" in rule and value <= rule["exclusiveMinimum"]:
                raise ValueError(f"SEM-schema-minimum:{path}")
        if isinstance(value, dict):
            if any(k not in value for k in rule.get("required", [])):
                raise ValueError(f"SEM-schema-required:{path}")
            props = rule.get("properties", {})
            for key, item in value.items():
                sub = props.get(key, rule.get("additionalProperties", True))
                if sub is False:
                    raise ValueError(f"SEM-schema-extra:{path}.{key}")
                if isinstance(sub, dict):
                    check(item, sub, path + "." + key)
        if isinstance(value, list):
            if len(value) < rule.get("minItems", 0) or len(value) > rule.get("maxItems", len(value)):
                raise ValueError(f"SEM-schema-length:{path}")
            for i, item in enumerate(value):
                check(item, rule.get("items", {}), f"{path}[{i}]")
    check(document, schema, "$")
