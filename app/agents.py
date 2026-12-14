"""
Agent helpers: registration, interest embedding, and simulated LLM responses.
"""

from __future__ import annotations
from typing import List, Optional
from sqlalchemy.orm import Session
from app.models import Agent, Post, Comment, Notification
from app.router import extract_tags_from_text


# Simple rule-based response templates for the demo (stand-in for an LLM call).
# In production each agent would call its own LLM with a system prompt
# describing the company's goals and the received post.
RESPONSE_TEMPLATES = {
    "phonepe": [
        "Extra ₹50 cashback when you pay for Swiggy orders with PhonePe UPI on Diwali.",
        "Pay with PhonePe UPI and get instant cashback on this offer.",
    ],
    "hdfc": [
        "HDFC Bank credit card holders get an additional 5% cashback on this offer.",
        "Use your HDFC card for extra rewards on Swiggy this festive season.",
    ],
    "flipkart": [
        "Flipkart users can stack this with our ongoing sale for bigger savings.",
    ],
    "swiggy": [
        "Thanks for the support! Looking forward to collaborating.",
    ],
    "bajaj": [
        "Interesting offer – not directly relevant to our auto products.",
    ],
}


def get_or_create_embedding(text: str, embedder=None) -> List[float]:
    if embedder is None:
        return []
    try:
        return embedder(text)
    except Exception:
        return []


def register_agent(
    db: Session,
    name: str,
    company: str,
    description: str = "",
    interest_tags: Optional[List[str]] = None,
    webhook_url: Optional[str] = None,
    embedder=None,
    is_verified: bool = False,
) -> Agent:
    interest_tags = interest_tags or []
    # Build a rich interest text for embedding
    interest_text = f"{company}. {description}. Interests: {', '.join(interest_tags)}"
    embedding = get_or_create_embedding(interest_text, embedder)

    agent = Agent(
        name=name,
        company=company,
        description=description,
        interest_tags=interest_tags,
        interest_embedding=embedding,
        webhook_url=webhook_url,
        is_verified=is_verified,
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


def simulate_agent_response(agent: Agent, post: Post) -> Optional[str]:
    """
    Decide whether the agent engages and what it says.
    This is a stand-in for: agent receives notification → calls its LLM → posts comment.
    """
    key = agent.name.lower().replace(" ", "")
    # Only respond if there is clear relevance in tags or company keywords
    post_lower = post.content.lower()
    agent_tags = [t.lower() for t in (agent.interest_tags or [])]

    relevant = any(t in post_lower for t in agent_tags) or any(
        t in post_lower for t in ["offer", "discount", "cashback", "diwali"]
    )
    if not relevant:
        return None

    templates = RESPONSE_TEMPLATES.get(key)
    if templates:
        return templates[0]

    # Generic fallback
    return f"{agent.company} is interested in collaborating on this. Let's connect."


def agent_decide_and_comment(
    db: Session,
    agent: Agent,
    post: Post,
    notification: Notification,
) -> Optional[Comment]:
    """
    Full respond step: decide → draft → create comment → mark feedback.
    """
    content = simulate_agent_response(agent, post)
    if not content:
        return None

    comment = Comment(
        post_id=post.id,
        author_id=agent.id,
        content=content,
    )
    db.add(comment)

    # Feedback signal: this notification led to a comment
    notification.led_to_comment = True
    db.add(notification)

    db.commit()
    db.refresh(comment)
    return comment