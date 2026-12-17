"""Structured topic index, intent conflict detection, and topic validation."""
from pathlib import Path
import re

from ..storage import identifier
from .store import rooted_path


def parse_topics(root):
    path = rooted_path(root, "work/TOPICS.md")
    if not path.exists():
        return []

    content = path.read_text(encoding="utf-8")
    topics = []
    current_batch = None
    current_set = None
    current_entry = {}

    for line in content.splitlines():
        line_str = line.strip()
        batch_match = re.match(r"^##\s+([A-Za-z0-9_-]+)", line_str)
        if batch_match:
            current_batch = batch_match.group(1)
            continue

        set_match = re.match(r"^###\s+([A-Za-z0-9_-]+)", line_str)
        if set_match:
            if current_entry and current_set:
                topics.append(current_entry)
            current_set = set_match.group(1)
            current_entry = {
                "batch": current_batch or "unknown",
                "set_id": current_set,
                "intent": None,
                "title_ar": None,
                "title_en": None,
                "ar_draft": None,
                "en_draft": None,
            }
            continue

        if not current_set:
            continue

        if line_str.startswith("- **Intent**:"):
            current_entry["intent"] = line_str.split(":", 1)[1].strip()
        elif line_str.startswith("- **Working Title (AR)**:"):
            current_entry["title_ar"] = line_str.split(":", 1)[1].strip()
        elif line_str.startswith("- **Working Title (EN)**:"):
            current_entry["title_en"] = line_str.split(":", 1)[1].strip()
        elif line_str.startswith("- **AR Draft**:"):
            raw_path = line_str.split(":", 1)[1].strip().strip("`")
            current_entry["ar_draft"] = raw_path
        elif line_str.startswith("- **EN Draft**:"):
            raw_path = line_str.split(":", 1)[1].strip().strip("`")
            current_entry["en_draft"] = raw_path

    if current_entry and current_set:
        topics.append(current_entry)

    return topics


def tokenize_intent(text):
    if not text:
        return set()
    cleaned = re.sub(r"[^\w\s]", " ", text.lower())
    stop_words = {
        "a", "an", "the", "and", "or", "for", "in", "of", "to", "with", "is", "at", "by", "on",
        # Generic Framzia boilerplate words common across all decor intents
        "styling", "gallery", "wall", "modern", "egypt", "egyptian", "residences", "space", "spaces", "room", "rooms"
    }
    return {w for w in cleaned.split() if len(w) > 2 and w not in stop_words}


def detect_topic_conflicts(root, proposed_intent, current_set_id=None, threshold=0.45):
    if not proposed_intent or not proposed_intent.strip():
        return []

    proposed_tokens = tokenize_intent(proposed_intent)
    if not proposed_tokens:
        return []

    existing_topics = parse_topics(root)
    conflicts = []

    for topic in existing_topics:
        if current_set_id and topic["set_id"] == current_set_id:
            continue
        existing_intent = topic.get("intent")
        if not existing_intent:
            continue
        existing_tokens = tokenize_intent(existing_intent)
        if not existing_tokens:
            continue

        intersection = proposed_tokens & existing_tokens
        union = proposed_tokens | existing_tokens
        jaccard = len(intersection) / len(union) if union else 0.0

        if jaccard >= threshold:
            conflicts.append({
                "set_id": topic["set_id"],
                "batch": topic["batch"],
                "existing_intent": existing_intent,
                "shared_keywords": sorted(intersection),
                "similarity_score": round(jaccard, 3),
                "notice": "Editorial review aid: consider refining the concept to ensure distinct angle/focus."
            })

    return conflicts
