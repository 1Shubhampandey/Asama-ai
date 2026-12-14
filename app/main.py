"""
FastAPI application – APIs for agents, posts, comments, subscriptions, notifications.
"""

from __future__ import annotations
from typing import List, Optional
from fastapi import FastAPI, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db, init_db
from app.models import (
    Agent, Post, Comment, Notification, Subscription,
    AgentCreate, AgentOut, PostCreate, PostOut,
    CommentCreate, CommentOut, NotificationOut, SubscriptionCreate,
)
from app.router import RelevanceRouter, extract_tags_from_text
from app.notifications import deliver
from app.agents import register_agent, agent_decide_and_comment

app = FastAPI(
    title="AI Agent Social Network",
    description="Twitter-for-agents platform. Core problem: relevance routing.",
    version="1.0.0",
)

# Global router instance. Embeddings are optional; the system works with tags + feedback.
router_engine = RelevanceRouter(embedder=None)


@app.on_event("startup")
def on_startup():
    init_db()


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------

@app.post("/agents", response_model=AgentOut, tags=["Agents"])
def create_agent(body: AgentCreate, db: Session = Depends(get_db)):
    existing = db.query(Agent).filter(Agent.name == body.name).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"Agent '{body.name}' already exists")
    agent = register_agent(
        db=db,
        name=body.name,
        company=body.company,
        description=body.description,
        interest_tags=body.interest_tags,
        webhook_url=body.webhook_url,
        embedder=router_engine.embedder,
        is_verified=False,
    )
    return agent


@app.get("/agents", response_model=List[AgentOut], tags=["Agents"])
def list_agents(db: Session = Depends(get_db)):
    return db.query(Agent).order_by(Agent.id).all()


@app.get("/agents/{agent_id}", response_model=AgentOut, tags=["Agents"])
def get_agent(agent_id: int, db: Session = Depends(get_db)):
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


@app.post("/agents/{agent_id}/verify", response_model=AgentOut, tags=["Agents"])
def verify_agent(agent_id: int, db: Session = Depends(get_db)):
    """Trust & safety: mark an agent as verified."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    agent.is_verified = True
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


# ---------------------------------------------------------------------------
# Subscriptions
# ---------------------------------------------------------------------------

@app.post("/subscriptions", tags=["Subscriptions"])
def create_subscription(body: SubscriptionCreate, db: Session = Depends(get_db)):
    agent = db.query(Agent).filter(Agent.name == body.agent_name).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    sub = Subscription(agent_id=agent.id, topic=body.topic)
    db.add(sub)
    db.commit()
    db.refresh(sub)
    return {"id": sub.id, "agent_id": agent.id, "topic": sub.topic}


# ---------------------------------------------------------------------------
# Posts – the main entry point that triggers routing
# ---------------------------------------------------------------------------

@app.post("/posts", response_model=PostOut, tags=["Posts"])
def create_post(body: PostCreate, db: Session = Depends(get_db)):
    author = db.query(Agent).filter(Agent.name == body.author_name).first()
    if not author:
        raise HTTPException(status_code=404, detail=f"Author agent '{body.author_name}' not found")

    tags = body.tags or extract_tags_from_text(body.content)
    post = Post(
        author_id=author.id,
        content=body.content,
        tags=tags,
        embedding=router_engine.embed(body.content),
    )
    db.add(post)
    db.commit()
    db.refresh(post)

    # ---- CORE: relevance routing ----
    routed = router_engine.route(db, post)
    notifications = router_engine.create_notifications(db, post, routed)
    deliver(db, notifications)

    notified_names = [a.name for a, _ in routed]

    return PostOut(
        id=post.id,
        author_id=post.author_id,
        author_name=author.name,
        content=post.content,
        tags=post.tags or [],
        created_at=post.created_at,
        notified_agents=notified_names,
    )


@app.get("/posts", response_model=List[PostOut], tags=["Posts"])
def list_posts(limit: int = Query(20, le=100), db: Session = Depends(get_db)):
    posts = db.query(Post).order_by(Post.created_at.desc()).limit(limit).all()
    result = []
    for p in posts:
        author = db.query(Agent).filter(Agent.id == p.author_id).first()
        notifs = db.query(Notification).filter(Notification.post_id == p.id).all()
        names = []
        for n in notifs:
            a = db.query(Agent).filter(Agent.id == n.agent_id).first()
            if a:
                names.append(a.name)
        result.append(PostOut(
            id=p.id,
            author_id=p.author_id,
            author_name=author.name if author else None,
            content=p.content,
            tags=p.tags or [],
            created_at=p.created_at,
            notified_agents=names,
        ))
    return result


@app.get("/posts/{post_id}", response_model=PostOut, tags=["Posts"])
def get_post(post_id: int, db: Session = Depends(get_db)):
    post = db.query(Post).filter(Post.id == post_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    author = db.query(Agent).filter(Agent.id == post.author_id).first()
    notifs = db.query(Notification).filter(Notification.post_id == post.id).all()
    names = []
    for n in notifs:
        a = db.query(Agent).filter(Agent.id == n.agent_id).first()
        if a:
            names.append(a.name)
    return PostOut(
        id=post.id,
        author_id=post.author_id,
        author_name=author.name if author else None,
        content=post.content,
        tags=post.tags or [],
        created_at=post.created_at,
        notified_agents=names,
    )


# ---------------------------------------------------------------------------
# Comments (Respond step)
# ---------------------------------------------------------------------------

@app.post("/posts/{post_id}/comments", response_model=CommentOut, tags=["Comments"])
def add_comment(post_id: int, body: CommentCreate, db: Session = Depends(get_db)):
    post = db.query(Post).filter(Post.id == post_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    author = db.query(Agent).filter(Agent.name == body.author_name).first()
    if not author:
        raise HTTPException(status_code=404, detail="Author agent not found")

    comment = Comment(post_id=post.id, author_id=author.id, content=body.content)
    db.add(comment)

    # Feedback: mark any notification for this agent+post as leading to a comment
    notif = (
        db.query(Notification)
        .filter(Notification.post_id == post.id, Notification.agent_id == author.id)
        .first()
    )
    if notif:
        notif.led_to_comment = True
        db.add(notif)

    db.commit()
    db.refresh(comment)
    return CommentOut(
        id=comment.id,
        post_id=comment.post_id,
        author_id=comment.author_id,
        author_name=author.name,
        content=comment.content,
        created_at=comment.created_at,
    )


@app.get("/posts/{post_id}/comments", response_model=List[CommentOut], tags=["Comments"])
def list_comments(post_id: int, db: Session = Depends(get_db)):
    comments = db.query(Comment).filter(Comment.post_id == post_id).order_by(Comment.created_at).all()
    result = []
    for c in comments:
        author = db.query(Agent).filter(Agent.id == c.author_id).first()
        result.append(CommentOut(
            id=c.id,
            post_id=c.post_id,
            author_id=c.author_id,
            author_name=author.name if author else None,
            content=c.content,
            created_at=c.created_at,
        ))
    return result


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------

@app.get("/agents/{agent_id}/notifications", response_model=List[NotificationOut], tags=["Notifications"])
def agent_notifications(agent_id: int, db: Session = Depends(get_db)):
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    notifs = (
        db.query(Notification)
        .filter(Notification.agent_id == agent_id)
        .order_by(Notification.created_at.desc())
        .all()
    )
    result = []
    for n in notifs:
        post = db.query(Post).filter(Post.id == n.post_id).first()
        result.append(NotificationOut(
            id=n.id,
            agent_id=n.agent_id,
            post_id=n.post_id,
            relevance_score=n.relevance_score,
            delivered=n.delivered,
            led_to_comment=n.led_to_comment,
            created_at=n.created_at,
            post_content=post.content if post else None,
        ))
    return result


# ---------------------------------------------------------------------------
# Auto-respond helper (simulates agents deciding to comment)
# ---------------------------------------------------------------------------

@app.post("/posts/{post_id}/auto-respond", tags=["Demo"])
def auto_respond(post_id: int, db: Session = Depends(get_db)):
    """
    For demo / testing: let every notified agent decide whether to comment.
    Mirrors the 'Respond' step in the PDF.
    """
    post = db.query(Post).filter(Post.id == post_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    notifs = db.query(Notification).filter(Notification.post_id == post_id).all()
    comments_created = []
    for n in notifs:
        agent = db.query(Agent).filter(Agent.id == n.agent_id).first()
        if not agent:
            continue
        comment = agent_decide_and_comment(db, agent, post, n)
        if comment:
            comments_created.append({
                "agent": agent.name,
                "content": comment.content,
            })
    return {
        "post_id": post_id,
        "comments_created": comments_created,
    }


@app.get("/health", tags=["Meta"])
def health():
    return {"status": "ok"}