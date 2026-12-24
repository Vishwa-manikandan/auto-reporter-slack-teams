"""Turn a list of messages into report items, and save the report.

Both report sources use this: messages a customer pastes in, and messages
synced from their Slack channels. Extraction uses the configured model when one
is live and falls back to the deterministic rule extractor otherwise. Every item
keeps a quote of the message it came from, so a reader can check it.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.message import Message
from app.models.report import Report
from app.models.report_item import ReportItem
from app.services.ai_provider import AIProviderFactory
from app.services.ai_status import provider_status
from app.services.rule_extractor import RuleExtractor

KEY_TO_CATEGORY = {
    "blockers": "blocker",
    "action_items": "action_item",
    "decisions": "decision",
    "bugs": "bug",
    "feature_requests": "feature_request",
}

AI_PROMPT = (
    "You extract status items from Slack messages. Return ONLY a JSON object with "
    "keys blockers, action_items, decisions, bugs, feature_requests. Each value is "
    "an array of objects with keys: text (string, quote or closely paraphrase the "
    "message), owner (string or null), msg_index (zero-based index of the supporting "
    "message), confidence (0-1). Include only items supported by the messages. "
    "Never invent owners or facts."
)

QUOTE_LIMIT = 280
# Model context and cost guard: the most recent messages are kept.
MAX_MESSAGES = 1000


def _rule_items(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [item.as_dict() for item in RuleExtractor().extract(messages)]


def _parse_json(raw: str) -> Dict[str, Any]:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("model did not return a JSON object")
    return data


def _ai_items(payload: Dict[str, Any], messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for key, category in KEY_TO_CATEGORY.items():
        entries = payload.get(key) or []
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, str):
                entry = {"text": entry}
            if not isinstance(entry, dict):
                continue
            text = (entry.get("text") or "").strip()
            if not text:
                continue
            index = entry.get("msg_index")
            if not isinstance(index, int) or not (0 <= index < len(messages)):
                index = None
            owner = entry.get("owner")
            if isinstance(owner, str) and owner.strip():
                owner = owner.strip().lstrip("@").lower()
            else:
                owner = None
            confidence = entry.get("confidence", 0.85)
            try:
                confidence = float(confidence)
            except (TypeError, ValueError):
                confidence = 0.85
            items.append(
                {
                    "category": category,
                    "text": text,
                    "msg_index": index,
                    "speaker": messages[index].get("user") if index is not None else None,
                    "owner": owner,
                    "confidence": round(max(0.0, min(1.0, confidence)), 2),
                    "cues": ["ai"],
                }
            )
    return items


def _summary(messages: int, items: List[Dict[str, Any]]) -> str:
    counts: Dict[str, int] = {}
    for item in items:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    labels = {
        "blocker": "blocker",
        "action_item": "action item",
        "decision": "decision",
        "bug": "bug",
        "feature_request": "feature request",
    }
    parts = []
    for category, label in labels.items():
        count = counts.get(category, 0)
        if count:
            parts.append(f"{count} {label}{'' if count == 1 else 's'}")
    if not parts:
        return f"{messages} messages analysed. No blockers, action items or decisions detected."
    return f"{messages} messages analysed: " + ", ".join(parts) + "."


async def extract_items(messages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Items for these messages, plus which method produced them."""
    status = provider_status()
    mode = "ai" if status["live"] else "rules"
    warning = None
    items: List[Dict[str, Any]] = []

    if mode == "ai":
        try:
            provider = AIProviderFactory.create(status["provider"])
            raw = await provider.generate(
                [{"index": index, "user": m.get("user"), "text": m.get("text")} for index, m in enumerate(messages)],
                AI_PROMPT,
            )
            items = _ai_items(_parse_json(raw), messages)
        except Exception as exc:  # fall back rather than losing the request
            mode = "rules"
            warning = f"{status['provider']} call failed ({type(exc).__name__}); used deterministic rules instead."

    if mode == "rules":
        items = _rule_items(messages)

    items.sort(key=lambda item: (item["msg_index"] if item["msg_index"] is not None else 10**6))
    return {"items": items, "mode": mode, "warning": warning, "status": status}


def save_report(
    db: Session,
    *,
    organization_id: int,
    messages: List[Dict[str, Any]],
    extraction: Dict[str, Any],
    report_type: str,
    title: str,
    period_start: datetime,
    period_end: datetime,
    workspace_id: Optional[int] = None,
    channel_id: Optional[int] = None,
) -> Report:
    items = extraction["items"]
    mode = extraction["mode"]
    status = extraction["status"]
    report = Report(
        organization_id=organization_id,
        workspace_id=workspace_id,
        channel_id=channel_id,
        report_type=report_type,
        period_start=period_start,
        period_end=period_end,
        title=title,
        executive_summary=_summary(len(messages), items),
        status="completed",
        ai_provider=status["provider"] if mode == "ai" else "rules",
        ai_model=status["model"] if mode == "ai" else None,
        report_data={
            "mode": mode,
            "requested_provider": status["requested_provider"],
            "message_count": len(messages),
            "warning": extraction.get("warning"),
            "counts": {c: sum(1 for item in items if item["category"] == c) for c in KEY_TO_CATEGORY.values()},
        },
    )
    db.add(report)
    db.flush()

    for position, item in enumerate(items):
        references = []
        index = item.get("msg_index")
        if index is not None and 0 <= index < len(messages):
            source = messages[index]
            references.append(
                {
                    "msg_index": index,
                    "speaker": item.get("speaker") or source.get("user"),
                    "quote": (source.get("text") or "")[:QUOTE_LIMIT],
                    "ts": source.get("ts"),
                    "cues": item.get("cues", []),
                }
            )
        db.add(
            ReportItem(
                report_id=report.id,
                category=item["category"],
                description=item["text"],
                assignee=item.get("owner"),
                confidence=item.get("confidence"),
                position=position,
                source_references=references or None,
                done=False,
            )
        )
    db.commit()
    db.refresh(report)
    return report


def _epoch(value: datetime) -> float:
    return value.replace(tzinfo=timezone.utc).timestamp()


def channel_messages(db: Session, channel_id: int, start: datetime, end: datetime) -> List[Dict[str, Any]]:
    """Synced messages from one channel in [start, end), oldest first. Times are naive UTC."""
    lo, hi = _epoch(start), _epoch(end)
    rows = db.query(Message).filter(Message.channel_id == channel_id).all()
    selected = []
    for row in rows:
        try:
            ts = float(row.slack_message_ts)
        except (TypeError, ValueError):
            continue
        if lo <= ts < hi and (row.text or "").strip():
            selected.append((ts, row))
    selected.sort(key=lambda pair: pair[0])
    selected = selected[-MAX_MESSAGES:]
    result = []
    for ts, row in selected:
        data = row.message_data or {}
        result.append(
            {
                "user": data.get("user_name") or data.get("user") or "unknown",
                "text": row.text,
                "ts": row.slack_message_ts,
            }
        )
    return result
