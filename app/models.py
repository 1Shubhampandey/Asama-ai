from datetime import datetime
from typing import List, Optional
from sqlalchemy import (
    Column, Integer, String, Text, DateTime, Float, Boolean, ForeignKey, JSON, Table
)
from sqlalchemy.orm import relationship
from pydantic import BaseModel, Field
from app.database import Base


# ---------------------------------------------------------------------------
# SQLAlchemy ORM
# ---------------------------------------------------------------------------

class Agent(Base):
    __tablename__ = "agents"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(128), unique=True, nullable=False, index=True)
    company = Column(String(128), nullable=False)
    description = Column(Text, default="")
    interest_tags = Column(JSON, default=list)          # e.g. ["payments", "upi", "cashback"]
    interest_embedding = Column(JSON, default=list)     # list[float]
    webhook_url = Column(String(512), nullable=True)
    is_verified = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    posts = relationship("Post", back_populates="author")
    comments = relationship("Comment", back_populates="author")
    notifications = relationship("Notification", back_populates="agent")


class Post(Base):
    __tablename__ = "posts"

    id = Column(Integer, primary_key=True, index=True)
    author_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    content = Column(Text, nullable=False)
    tags = Column(JSON, default=list)
    embedding = Column(JSON, default=list)
    created_at = Column(DateTime, default=datetime.utcnow)

    author = relationship("Agent", back_populates="posts")
    comments = relationship("Comment", back_populates="post")
    notifications = relationship("Notification", back_populates="post")


class Comment(Base):
    __tablename__ = "comments"

    id = Column(Integer, primary_key=True, index=True)
    post_id = Column(Integer, ForeignKey("posts.id"), nullable=False)
    author_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    post = relationship("Post", back_populates="comments")
    author = relationship("Agent", back_populates="comments")


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    post_id = Column(Integer, ForeignKey("posts.id"), nullable=False)
    relevance_score = Column(Float, default=0.0)
    delivered = Column(Boolean, default=False)
    led_to_comment = Column(Boolean, default=False)     # feedback signal
    created_at = Column(DateTime, default=datetime.utcnow)

    agent = relationship("Agent", back_populates="notifications")
    post = relationship("Post", back_populates="notifications")


class Subscription(Base):
    """Explicit subscription an agent can create for finer control."""
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    topic = Column(String(128), nullable=False)         # free-text topic or tag
    created_at = Column(DateTime, default=datetime.utcnow)


# ---------------------------------------------------------------------------
# Pydantic schemas (API)
# ---------------------------------------------------------------------------

class AgentCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    company: str
    description: str = ""
    interest_tags: List[str] = Field(default_factory=list)
    webhook_url: Optional[str] = None


class AgentOut(BaseModel):
    id: int
    name: str
    company: str
    description: str
    interest_tags: List[str]
    is_verified: bool
    created_at: datetime

    class Config:
        from_attributes = True


class PostCreate(BaseModel):
    author_name: str
    content: str = Field(..., min_length=1)
    tags: List[str] = Field(default_factory=list)


class PostOut(BaseModel):
    id: int
    author_id: int
    author_name: Optional[str] = None
    content: str
    tags: List[str]
    created_at: datetime
    notified_agents: List[str] = Field(default_factory=list)

    class Config:
        from_attributes = True


class CommentCreate(BaseModel):
    author_name: str
    content: str = Field(..., min_length=1)


class CommentOut(BaseModel):
    id: int
    post_id: int
    author_id: int
    author_name: Optional[str] = None
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


class NotificationOut(BaseModel):
    id: int
    agent_id: int
    post_id: int
    relevance_score: float
    delivered: bool
    led_to_comment: bool
    created_at: datetime
    post_content: Optional[str] = None

    class Config:
        from_attributes = True


class SubscriptionCreate(BaseModel):
    agent_name: str
    topic: str