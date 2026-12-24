"""Evidence-linked classic vehicle domains and conservative reuse queries.

A relationship is knowledge, not permission to call a writer. Per-file codec
and product capabilities remain the owners of executable operations.
"""
import collections
import json
from pathlib import Path

DATA = Path(__file__).with_name("vehicle_correlation.json")
RELATIONSHIPS = ("IDENTICAL", "BYTE_COMPATIBLE", "LAYOUT_COMPATIBLE",
                 "SEMANTICALLY_IDENTICAL", "SEMANTIC_SUCCESSOR", "TRANSLATABLE",
                 "PLATFORM_ENCODING_ONLY", "REAUTHOR_REQUIRED", "NO_EQUIVALENT", "UNKNOWN")
PORTABILITY = ("DIRECT_COPY", "FIELD_REMAP", "ENUM_REMAP", "STRUCTURAL_TRANSLATION",
               "GEOMETRY_REENCODE", "REAUTHOR", "DROP", "REFUSE", "UNKNOWN")
RENDER = frozenset(("vertex_format", "index_strip", "batches", "quantization",
                    "normals", "uv", "prelight_color", "platform_gpu_payload"))

def load(path=None):
    data = json.loads(Path(path or DATA).read_text(encoding="utf-8"))
    if data.get("schema") != 1:
        raise ValueError("unknown vehicle correlation schema")
    return data

def compare(source, target, domain, data=None):
    """One evidence-scoped relationship, with both witnesses and its reason."""
    data = data or load()
    profiles = {p["id"]: p for p in data["profiles"]}
    a, b = data["cells"][source][domain], data["cells"][target][domain]
    pa, pb = profiles[source], profiles[target]
    relation, reason = "UNKNOWN", "one or both representations are not established"
    known = a["confidence"] != "UNKNOWN" and b["confidence"] != "UNKNOWN"
    same_concept = bool(a.get("semantic_id")) and a.get("semantic_id") == b.get("semantic_id")
    exact_fields = ("layout_id", "location", "size_count", "owner", "debug_name", "endian")
    same_layout = bool(a.get("layout_id")) and all(a.get(k) == b.get(k) for k in exact_fields)
    ps2_lineage = (pa["platform"] == pb["platform"] == "PS2"
                   and pa["generation"] in ("gen2", "gen3")
                   and pb["generation"] in ("gen2", "gen3"))
    if known:
        if source == target:
            relation, reason = "IDENTICAL", "the same scoped representation"
        elif same_concept and same_layout:
            relation, reason = "LAYOUT_COMPATIBLE", "same measured location, size, owner, and byte order; values and populated counts still differ per asset"
        elif domain in RENDER and same_concept and a["parser"] and b["parser"]:
            if pa["platform"] != pb["platform"]:
                relation, reason = "PLATFORM_ENCODING_ONLY", "decoded attribute concept corresponds; GPU packing requires a platform adapter"
            else:
                relation, reason = "TRANSLATABLE", "both decode normalized attributes; packing or stream arity differs and target encoder availability is separate"
        elif ps2_lineage and pa["generation"] != pb["generation"] and domain in ("bones", "bone_weights", "deformation_zones", "part_flex"):
            relation, reason = "REAUTHOR_REQUIRED", "consumer-proven car/part domains change from 8/2 to Normal19 or Large17/3; third part domain animates independently, so general dynamic mapping is not proved"
        elif ps2_lineage and same_concept and domain in ("tags", "lights", "exhaust", "emitters", "glass_states", "class_type", "hinges"):
            relation, reason = "SEMANTICALLY_IDENTICAL", "PS2 debug enum/record and consumer correspondence establishes the concept; offsets and populated counts require remapping"
        elif ps2_lineage and same_concept and pa["generation"] == pb["generation"] and domain == "object_table":
            relation, reason = "SEMANTICALLY_IDENTICAL", "the same slot semantics use different pointer bases; pointers must be rebased, never copied by layout identity"
        elif ps2_lineage and same_concept and pa["generation"] == pb["generation"] and domain == "vehicle_header":
            relation, reason = "SEMANTIC_SUCCESSOR", "the same vehicle-header concepts have version-specific sizes and offsets; use the measured header adapter"
        elif ps2_lineage and pa["generation"] != pb["generation"] and domain in ("object_table", "part_slots", "detachable_parts", "wheels", "part_local_transforms", "vehicle_header"):
            relation, reason = "SEMANTIC_SUCCESSOR", "debug and raw directory controls establish the 6-part/8-debris versus 8-part family delta; ordinal identity is not assumed"
    action = {"IDENTICAL": "DIRECT_COPY", "BYTE_COMPATIBLE": "DIRECT_COPY",
              "LAYOUT_COMPATIBLE": "FIELD_REMAP", "SEMANTICALLY_IDENTICAL": "FIELD_REMAP",
              "SEMANTIC_SUCCESSOR": "STRUCTURAL_TRANSLATION", "TRANSLATABLE": "GEOMETRY_REENCODE",
              "PLATFORM_ENCODING_ONLY": "GEOMETRY_REENCODE", "REAUTHOR_REQUIRED": "REAUTHOR",
              "NO_EQUIVALENT": "REFUSE", "UNKNOWN": "UNKNOWN"}[relation]
    return dict(domain=domain, relationship=relation, portability=action, reason=reason,
                evidence=sorted(set(a["evidence"] + b["evidence"])),
                writer_owner_available=bool(b["writer"]),
                limitation="knowledge relationship does not grant an automatic port or runtime acceptance")

def pair(source, target, data=None):
    data = data or load()
    rows = [compare(source, target, d["key"], data) for d in data["domains"]]
    return dict(source=source, target=target, denominator=len(rows),
                relationships=dict(collections.Counter(r["relationship"] for r in rows)),
                portability=dict(collections.Counter(r["portability"] for r in rows)), domains=rows)

def document(data=None):
    data = data or load()
    result = dict(data)
    result["pairs"] = [pair(a["id"], b["id"], data) for a in data["profiles"]
                       for b in data["profiles"] if a["id"] != b["id"]]
    return result

def validate(data=None):
    data = data or load()
    errors = []
    keys = [d["key"] for d in data["domains"]]
    if len(set(keys)) != len(keys): errors.append("duplicate domains")
    ids = [p["id"] for p in data["profiles"]]
    if len(set(ids)) != len(ids): errors.append("duplicate profiles")
    if set(data["cells"]) != set(ids): errors.append("profile/cell ownership mismatch")
    required = {"representation", "owner", "location", "size_count", "version", "endian",
                "debug_name", "parser", "writer", "evidence", "confidence", "semantic_id", "layout_id"}
    for profile in data["profiles"]:
        cells = data["cells"].get(profile["id"], {})
        if set(cells) != set(keys): errors.append(profile["id"] + " has incomplete domain coverage")
        for key, cell in cells.items():
            if not required <= set(cell): errors.append(profile["id"] + "/" + key + " lacks required fields")
            if cell.get("confidence") != "UNKNOWN" and not cell.get("evidence"):
                errors.append(profile["id"] + "/" + key + " has no witness")
    return errors


def documentation_pages(directory, data=None):
    """Deterministic canonical matrix/portability views from one JSON owner."""
    data = data or load()
    directory = Path(directory)
    doc = document(data)
    profiles = data["profiles"]
    confidence = collections.Counter(c["confidence"] for cells in data["cells"].values() for c in cells.values())
    matrix = ["# Vehicle semantic correlation matrix", "",
        "Generated from srcsdk.knowledge.vehicle_correlation.json. " + str(len(data["domains"])) +
        " domains × " + str(len(profiles)) + " scoped families; " + str(len(doc["pairs"])) + " directed pairs.", "",
        "Every representation, owner, location, size/count, version, endian, source/debug name, parser/writer, evidence and confidence is in the [JSON](VEHICLE_SEMANTIC_CORRELATION_MATRIX.json). Superseded claims remain attached to corrected cells. A relationship is knowledge, not writer permission or runtime acceptance.", "",
        "Confidence populations: " + "; ".join(k + ":" + str(v) for k,v in sorted(confidence.items())) + ". Non-UNKNOWN includes INFERRED; no overall RE percentage.", "",
        "## Scope", ""]
    matrix += ["- " + p["id"] + ": " + p["title"] + " / " + p["platform"] + "; " + p["vehicle_family"] for p in profiles]
    matrix += ["", "## Domain × family", "", "| Domain | " + " | ".join(p["id"] for p in profiles) + " |",
               "|---|" + "---|" * len(profiles)]
    for domain in data["domains"]:
        key = domain["key"]
        matrix.append("| " + key + " | " + " | ".join(data["cells"][p["id"]][key]["confidence"] for p in profiles) + " |")
    matrix += ["", "## Queryable reuse by domain", "",
        "Use python -m srcsdk.tools.vehiclecorrelation --pair SOURCE TARGET. Every pair has an explicit58-domain denominator and domain rows for each numerator. Platform encodings require their native adapter; unsupported header offsets and independent damage domains are never silently copied.", "",
        "Current closures: [frontier report](FIRST_BAD_BOUNDARY_CLOSURE.md), [rig](VEHICLE_RIG_TRANSLATION.md), [GC](B1_GC_VEHICLE_CLOSURE.md), [PSP](PSP_VEHICLE_WRITE_STATE.md), [X360](X360_VEHICLE_FRONTIER.md).", ""]
    ports = ["# Vehicle portability matrix", "",
        "Generated from the same semantic owner. All directed pairs carry per-domain obligations in the [JSON](VEHICLE_SEMANTIC_CORRELATION_MATRIX.json). These are not newly implemented converters or game cold-boot certificates.", "",
        "| Source → target | Declared domains | Action counts |", "|---|---:|---|"]
    for row in doc["pairs"]:
        ports.append("| " + row["source"] + " → " + row["target"] + " | " + str(row["denominator"]) + " | " + "; ".join(k + ":" + str(v) for k,v in sorted(row["portability"].items())) + " |")
    ports += ["", "Existing six PS2 port directions remain84 semantic passes /12 legitimate excess-part refusals across96 controls. Same-family later conversion preserves the source rig; general B3↔later dynamic rig mapping remains explicit reauthor/refuse. Native platform field-return permissions are owned by per-file adapters and Product Capability Contracts.", ""]
    return {str(directory/"VEHICLE_SEMANTIC_CORRELATION_MATRIX.json"):json.dumps(doc,indent=2)+"\n",
            str(directory/"VEHICLE_SEMANTIC_CORRELATION_MATRIX.md"):"\n".join(matrix),
            str(directory/"VEHICLE_PORTABILITY_MATRIX.md"):"\n".join(ports)}
