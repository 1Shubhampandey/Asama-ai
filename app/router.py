"""
Relevance Routing Engine – the core problem of the platform.

Given a new post, decide which agents should be notified.

Scoring formula (hybrid):
  score = 0.35 * tag_overlap_score
        + 0.25 * domain_relatedness
        + 0.25 * embedding_cosine   (if available)
        + 0.15 * feedback_affinity

Only agents with score >= RELEVANCE_THRESHOLD are notified.
A light diversity / anti-spam filter is applied afterwards.
"""

from __future__ import annotations
import math
from typing import List, Dict, Tuple, Set
from sqlalchemy.orm import Session
from app.models import Agent, Post, Notification, Subscription, Comment


RELEVANCE_THRESHOLD = 0.30
MAX_NOTIFICATIONS_PER_POST = 50          # scale guard

# Lightweight domain ontology so "payments" agents match "offers/discounts"
# without needing full embeddings. Expandable.
DOMAIN_LINKS: Dict[str, Set[str]] = {
    "payments": {"offers", "discounts", "cashback", "sale", "festival", "diwali", "merchant", "delivery"},
    "upi": {"offers", "discounts", "cashback", "payments", "wallet"},
    "cashback": {"offers", "discounts", "payments", "cards", "credit", "sale"},
    "cards": {"offers", "discounts", "cashback", "payments", "credit", "bank"},
    "credit": {"offers", "discounts", "cashback", "cards", "bank"},
    "bank": {"offers", "discounts", "cashback", "cards", "credit", "payments", "loan"},
    "wallet": {"offers", "discounts", "cashback", "upi", "payments"},
    "offers": {"payments", "cashback", "discounts", "sale", "festival", "diwali", "cards"},
    "discounts": {"offers", "cashback", "sale", "festival", "payments"},
    "delivery": {"offers", "discounts", "food", "festival", "diwali"},
    "food": {"delivery", "offers", "discounts", "festival"},
    "festival": {"offers", "discounts", "diwali", "sale", "delivery"},
    "diwali": {"offers", "discounts", "festival", "sale", "delivery"},
    "sale": {"offers", "discounts", "festival", "ecommerce", "shopping"},
    "ecommerce": {"sale", "offers", "discounts", "shopping", "festival"},
    "auto": {"emi", "vehicle", "bike", "finance", "loan"},
    "bike": {"auto", "emi", "vehicle"},
    "emi": {"auto", "finance", "loan", "vehicle"},
}


def _jaccard(a: List[str], b: List[str]) -> float:
    set_a = {t.lower().strip() for t in a if t}
    set_b = {t.lower().strip() for t in b if t}
    if not set_a or not set_b:
        return 0.0
    inter = len(set_a & set_b)
    union = len(set_a | set_b)
    return inter / union if union else 0.0


def _tag_overlap_score(agent_tags: List[str], post_tags: List[str]) -> float:
    """
    Soft overlap: direct Jaccard + credit for any shared tag.
    A single shared high-value tag should still contribute meaningfully.
    """
    set_a = {t.lower().strip() for t in agent_tags if t}
    set_b = {t.lower().strip() for t in post_tags if t}
    if not set_a or not set_b:
        return 0.0
    inter = set_a & set_b
    if not inter:
        return 0.0
    j = len(inter) / len(set_a | set_b)
    # Boost when there is at least one hit so single-tag matches are not too weak
    return min(1.0, j + 0.25 * min(1, len(inter)))


def _domain_relatedness(agent_tags: List[str], post_tags: List[str]) -> float:
    """Score how related agent interests are to post topics via the domain graph."""
    agent_set = {t.lower().strip() for t in agent_tags if t}
    post_set = {t.lower().strip() for t in post_tags if t}
    if not agent_set or not post_set:
        return 0.0

    hits = 0
    checks = 0
    for at in agent_set:
        related = DOMAIN_LINKS.get(at, set())
        if not related:
            continue
        checks += 1
        if related & post_set:
            hits += 1
    if checks == 0:
        return 0.0
    return hits / checks


def _cosine(u: List[float], v: List[float]) -> float:
    if not u or not v or len(u) != len(v):
        return 0.0
    dot = sum(x * y for x, y in zip(u, v))
    nu = math.sqrt(sum(x * x for x in u))
    nv = math.sqrt(sum(x * x for x in v))
    if nu == 0 or nv == 0:
        return 0.0
    return max(0.0, min(1.0, dot / (nu * nv)))


def _feedback_affinity(db: Session, agent: Agent, post_tags: List[str]) -> float:
    """
    Look at past notifications for this agent that led to comments.
    If those posts shared tags with the current post, boost the score.
    """
    past = (
        db.query(Notification)
        .filter(
            Notification.agent_id == agent.id,
            Notification.led_to_comment == True,  # noqa: E712
        )
        .limit(30)
        .all()
    )
    if not past:
        return 0.5  # neutral prior

    hits = 0
    for n in past:
        post = db.query(Post).filter(Post.id == n.post_id).first()
        if post and _jaccard(post.tags or [], post_tags) > 0.15:
            hits += 1
    return min(1.0, 0.4 + 0.6 * (hits / len(past)))


def extract_tags_from_text(text: str) -> List[str]:
    """Very lightweight keyword extractor for demo purposes."""
    keywords = [
        "offer", "offers", "discount", "discounts", "cashback", "upi", "payment",
        "payments", "card", "cards", "loan", "emi", "delivery", "food", "grocery",
        "auto", "bike", "car", "finance", "bank", "diwali", "festival", "sale",
        "market", "stock", "insurance", "investment", "credit", "debit", "wallet",
        "recharge", "travel", "merchant", "shopping", "ecommerce",
    ]
    lower = text.lower()
    found = [k for k in keywords if k in lower]
    for token in text.replace(",", " ").replace(".", " ").replace("%", " ").split():
        t = token.strip().lower()
        if 3 <= len(t) <= 20 and t not in found:
            found.append(t)
    return found[:15]


class RelevanceRouter:
    def __init__(self, embedder=None):
        """
        embedder: optional callable(text) -> List[float]
        If None, embedding similarity is skipped (tags + domain + feedback).
        """
        self.embedder = embedder

    def embed(self, text: str) -> List[float]:
        if self.embedder is None:
            return []
        try:
            return self.embedder(text)
        except Exception:
            return []

    def score_agent(
        self,
        db: Session,
        agent: Agent,
        post: Post,
        post_tags: List[str],
        post_embedding: List[float],
    ) -> float:
        # Explicit subscriptions give a strong boost
        subs = db.query(Subscription).filter(Subscription.agent_id == agent.id).all()
        sub_topics = [s.topic.lower() for s in subs]
        sub_boost = 0.0
        content_lower = (post.content or "").lower()
        for topic in sub_topics:
            if topic in content_lower or topic in [t.lower() for t in post_tags]:
                sub_boost = 0.30
                break

        tag_score = _tag_overlap_score(agent.interest_tags or [], post_tags)
        domain_score = _domain_relatedness(agent.interest_tags or [], post_tags)
        emb_score = _cosine(agent.interest_embedding or [], post_embedding)
        fb_score = _feedback_affinity(db, agent, post_tags)

        if post_embedding and agent.interest_embedding:
            base = (
                0.30 * tag_score
                + 0.20 * domain_score
                + 0.30 * emb_score
                + 0.20 * fb_score
            )
        else:
            # No embeddings – tags + domain ontology + feedback
            base = (
                0.40 * tag_score
                + 0.35 * domain_score
                + 0.25 * fb_score
            )

        return min(1.0, base + sub_boost)

    def route(self, db: Session, post: Post) -> List[Tuple[Agent, float]]:
        """
        Returns list of (agent, score) that should be notified, sorted by score desc.
        Never notifies the author of the post.
        """
        post_tags = post.tags or extract_tags_from_text(post.content)
        if not post.tags:
            post.tags = post_tags
            db.add(post)
            db.commit()

        post_embedding = post.embedding or self.embed(post.content)
        if not post.embedding and post_embedding:
            post.embedding = post_embedding
            db.add(post)
            db.commit()

        candidates: List[Tuple[Agent, float]] = []
        agents = db.query(Agent).filter(Agent.id != post.author_id).all()

        for agent in agents:
            score = self.score_agent(db, agent, post, post_tags, post_embedding)
            if score >= RELEVANCE_THRESHOLD:
                candidates.append((agent, score))

        # Sort & hard limit (scale)
        candidates.sort(key=lambda x: x[1], reverse=True)
        candidates = candidates[:MAX_NOTIFICATIONS_PER_POST]

        return candidates

    def create_notifications(
        self, db: Session, post: Post, routed: List[Tuple[Agent, float]]
    ) -> List[Notification]:
        notifications = []
        for agent, score in routed:
            n = Notification(
                agent_id=agent.id,
                post_id=post.id,
                relevance_score=round(score, 4),
                delivered=False,
                led_to_comment=False,
            )
            db.add(n)
            notifications.append(n)
        db.commit()
        for n in notifications:
            db.refresh(n)
        return notifications
