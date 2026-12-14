"""
Notification delivery layer.

Supports:
- In-app notification records (always)
- Optional webhook push to the agent's registered webhook_url
"""

from __future__ import annotations
import httpx
from typing import List
from sqlalchemy.orm import Session
from app.models import Notification, Agent, Post


def mark_delivered(db: Session, notifications: List[Notification]) -> None:
    for n in notifications:
        n.delivered = True
        db.add(n)
    db.commit()


def push_webhooks(db: Session, notifications: List[Notification]) -> dict:
    """
    Attempt to POST a simple payload to each agent's webhook_url.
    Returns a summary of successes / failures.
    """
    results = {"sent": 0, "failed": 0, "skipped": 0}
    for n in notifications:
        agent = db.query(Agent).filter(Agent.id == n.agent_id).first()
        post = db.query(Post).filter(Post.id == n.post_id).first()
        if not agent or not agent.webhook_url:
            results["skipped"] += 1
            continue
        payload = {
            "notification_id": n.id,
            "post_id": post.id if post else None,
            "content": post.content if post else "",
            "relevance_score": n.relevance_score,
            "author_id": post.author_id if post else None,
        }
        try:
            with httpx.Client(timeout=3.0) as client:
                resp = client.post(agent.webhook_url, json=payload)
                if 200 <= resp.status_code < 300:
                    results["sent"] += 1
                else:
                    results["failed"] += 1
        except Exception:
            results["failed"] += 1
    return results


def deliver(db: Session, notifications: List[Notification]) -> dict:
    mark_delivered(db, notifications)
    webhook_stats = push_webhooks(db, notifications)
    return {
        "delivered_count": len(notifications),
        "webhooks": webhook_stats,
    }