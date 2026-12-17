from datetime import date
import math
import re
from urllib.parse import unquote, urlsplit

from .validation import (borders, content_hash, dimensions, nonempty_text, object_fields,
                         positive_cm)


FACT_FIELDS = ("source_sha256", "product_id", "name", "url", "supported_print_sizes_cm", "physical_variants",
               "optional_facts", "evidence")
EVIDENCE_GROUPS = ("identity", "destination", "print_sizes", "physical", "reachability")


def destination_url(address):
    if not isinstance(address, str) or not address or address != address.strip():
        return False
    decoded = unquote(address)
    if any(ord(char) <= 32 for char in decoded) or "\\" in decoded:
        return False
    try:
        parsed = urlsplit(address)
        return (parsed.scheme == "https" and parsed.hostname in ("framzia.com", "www.framzia.com")
                and not parsed.username and not parsed.password and parsed.port in (None, 443)
                and bool(parsed.path.strip("/")) and not parsed.fragment
                and not any(part in (".", "..") for part in unquote(parsed.path).split("/")))
    except ValueError:
        return False


def nullable_text(entry, label):
    if entry is not None and not isinstance(entry, str):
        raise ValueError(f"{label} must be text or null while unknown.")


def observation_evidence(evidence, label):
    object_fields(evidence, ("text", "observed_at"), label)
    nonempty_text(evidence["text"], f"{label}.text")
    raw_date = evidence["observed_at"]
    if not isinstance(raw_date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date):
        raise ValueError(f"{label}.observed_at must use YYYY-MM-DD.")
    try:
        observed = date.fromisoformat(raw_date)
    except ValueError as error:
        raise ValueError(f"{label}.observed_at is not a valid date.") from error
    if observed > date.today():
        raise ValueError(f"{label}.observed_at cannot be in the future.")


def variant_shape(variant):
    object_fields(variant, ("print", "outer_frame", "mat_cm", "frame_cm"), "physical variant")
    dimensions(variant["print"], "physical variant.print")
    if variant["outer_frame"] is not None:
        dimensions(variant["outer_frame"], "physical variant.outer_frame")
    for field in ("mat_cm", "frame_cm"):
        if variant[field] is not None:
            borders(variant[field], f"physical variant.{field}")


def fact_shape(facts):
    object_fields(facts, FACT_FIELDS, "product-fact candidate")
    content_hash(facts["source_sha256"], "product source_sha256")
    for field in ("product_id", "name", "url"):
        nullable_text(facts[field], f"product.{field}")
    for field in ("supported_print_sizes_cm", "physical_variants"):
        if not isinstance(facts[field], list):
            raise ValueError(f"product.{field} must be a list; use [] while unknown.")
    for size in facts["supported_print_sizes_cm"]:
        dimensions(size, "supported print size")
    for variant in facts["physical_variants"]:
        variant_shape(variant)
    if not isinstance(facts["optional_facts"], dict) or not isinstance(facts["evidence"], dict):
        raise ValueError("product.optional_facts and product.evidence must be objects.")
    allowed = set(EVIDENCE_GROUPS) | set(facts["optional_facts"])
    for group, evidence in facts["evidence"].items():
        if group not in allowed:
            raise ValueError(f"Unknown product evidence group: {group}.")
        observation_evidence(evidence, f"evidence.{group}")
    for field, entry in facts["optional_facts"].items():
        nonempty_text(field, "optional fact name")
        if field in EVIDENCE_GROUPS or field in FACT_FIELDS or field in ("verification", "approved", "review_status"):
            raise ValueError("Optional facts cannot impersonate reserved fields or decision authority.")
        nonempty_text(entry, f"optional_facts.{field}")


def variant_issues(variant, sizes):
    issues = []
    if variant["print"] not in sizes:
        issues.append("Physical variant print dimensions are not in supported_print_sizes_cm.")
    unknown = [field for field in ("outer_frame", "mat_cm", "frame_cm") if variant[field] is None]
    if unknown:
        return issues + [f"Physical variant {variant['print']}: unknown {', '.join(unknown)}; unknown is not zero."]
    for axis, sides in (("width_cm", ("left", "right")), ("height_cm", ("top", "bottom"))):
        expected = variant["print"][axis] + sum(variant[field][side]
                                               for field in ("mat_cm", "frame_cm") for side in sides)
        positive_cm(expected, "physical outer-frame total")
        if not math.isclose(expected, variant["outer_frame"][axis], rel_tol=1e-9, abs_tol=1e-9):
            issues.append("Physical outer frame must equal print plus mat and frame borders.")
    return issues


def fact_issues(facts):
    issues = [f"Product {field} is unknown; supply the observed value and evidence."
              for field in ("product_id", "name", "url") if not (facts[field] or "").strip()]
    if facts["url"] and not destination_url(facts["url"]):
        issues.append("Product destination must be an actual HTTPS Framzia product path without credentials or redirects to another host.")
    if not facts["supported_print_sizes_cm"]:
        issues.append("Supported print dimensions in centimeters are unknown.")
    if not facts["physical_variants"]:
        issues.append("Physical frame, mat and outer dimensions are unknown; provide a measured product variant.")
    for group in ("identity", "destination", "print_sizes", "physical", *facts["optional_facts"]):
        if group not in facts["evidence"]:
            issues.append(f"Missing {group} evidence with text and observed_at date.")
    for variant in facts["physical_variants"]:
        issues.extend(variant_issues(variant, facts["supported_print_sizes_cm"]))
    seen = set()
    for variant in facts["physical_variants"]:
        size = (variant["print"]["width_cm"], variant["print"]["height_cm"])
        if size in seen:
            issues.append("Conflicting or duplicate physical variants for the same print dimensions.")
        seen.add(size)
    return issues
