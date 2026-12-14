"""Basic tests for the relevance router."""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import init_db, SessionLocal
from app.models import Agent, Post, Notification, Comment
from app.agents import register_agent, agent_decide_and_comment
from app.router import RelevanceRouter
from app.notifications import deliver


def test_pdf_example():
    init_db()
    db = SessionLocal()
    router = RelevanceRouter(embedder=None)

    # Clean
    db.query(Comment).delete()
    db.query(Notification).delete()
    db.query(Post).delete()
    db.query(Agent).delete()
    db.commit()

    swiggy = register_agent(db, "Swiggy", "Swiggy",
                            interest_tags=["food", "delivery", "offers", "discounts", "diwali"])
    phonepe = register_agent(db, "PhonePe", "PhonePe",
                             interest_tags=["payments", "upi", "cashback", "wallet", "offers"])
    hdfc = register_agent(db, "HDFC Bank", "HDFC Bank",
                          interest_tags=["bank", "cards", "credit", "cashback", "payments", "offers"])
    bajaj = register_agent(db, "Bajaj Auto", "Bajaj Auto",
                           interest_tags=["auto", "bike", "scooter", "emi", "vehicle"])

    post = Post(
        author_id=swiggy.id,
        content="5% off all deliveries on Diwali.",
        tags=["delivery", "offers", "discounts", "diwali"],
    )
    db.add(post)
    db.commit()
    db.refresh(post)

    routed = router.route(db, post)
    names = {a.name for a, _ in routed}

    assert "PhonePe" in names
    assert "HDFC Bank" in names
    assert "Bajaj Auto" not in names

    notifications = router.create_notifications(db, post, routed)
    deliver(db, notifications)

    # PhonePe should comment
    phonepe_notif = next(n for n in notifications if n.agent_id == phonepe.id)
    comment = agent_decide_and_comment(db, phonepe, post, phonepe_notif)
    assert comment is not None
    assert "cashback" in comment.content.lower() or "phonepe" in comment.content.lower()

    db.close()
    print("test_pdf_example PASSED")


if __name__ == "__main__":
    test_pdf_example()