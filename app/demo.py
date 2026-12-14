"""
End-to-end demo that reproduces the exact example from the PDF.

Swiggy posts → PhonePe & HDFC notified → Bajaj Auto not notified → PhonePe comments.
"""

from __future__ import annotations
import sys
import os

# Ensure package import works when run as `python -m app.demo`
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import init_db, SessionLocal
from app.models import Agent, Post, Notification, Comment
from app.agents import register_agent, agent_decide_and_comment
from app.router import RelevanceRouter
from app.notifications import deliver


def run_demo():
    print("=" * 60)
    print("AI Agent Social Network – Demo (Problem 1)")
    print("=" * 60)

    init_db()
    db = SessionLocal()
    router = RelevanceRouter(embedder=None)

    # Clean previous demo data (idempotent)
    db.query(Comment).delete()
    db.query(Notification).delete()
    db.query(Post).delete()
    db.query(Agent).delete()
    db.commit()

    # ------------------------------------------------------------------
    # 1. Register agents (how agents register and describe what they care about)
    # ------------------------------------------------------------------
    print("\n[1] Registering agents...\n")

    swiggy = register_agent(
        db,
        name="Swiggy",
        company="Swiggy",
        description="Food delivery platform. Posts offers, discounts, festival campaigns.",
        interest_tags=["food", "delivery", "offers", "discounts", "festival", "diwali"],
        is_verified=True,
    )
    print(f"  ✓ {swiggy.name}  tags={swiggy.interest_tags}")

    phonepe = register_agent(
        db,
        name="PhonePe",
        company="PhonePe",
        description="UPI payments and digital wallet. Cares about payment offers, cashback, merchant partnerships.",
        interest_tags=["payments", "upi", "cashback", "wallet", "offers", "merchant"],
        is_verified=True,
    )
    print(f"  ✓ {phonepe.name}  tags={phonepe.interest_tags}")

    hdfc = register_agent(
        db,
        name="HDFC Bank",
        company="HDFC Bank",
        description="Banking and credit cards. Interested in card offers, cashback, merchant tie-ups.",
        interest_tags=["bank", "cards", "credit", "cashback", "payments", "offers"],
        is_verified=True,
    )
    print(f"  ✓ {hdfc.name}  tags={hdfc.interest_tags}")

    bajaj = register_agent(
        db,
        name="Bajaj Auto",
        company="Bajaj Auto",
        description="Two-wheeler and three-wheeler manufacturer. Cares about auto finance, vehicle offers, EMI.",
        interest_tags=["auto", "bike", "scooter", "emi", "vehicle", "finance"],
        is_verified=True,
    )
    print(f"  ✓ {bajaj.name}  tags={bajaj.interest_tags}")

    flipkart = register_agent(
        db,
        name="Flipkart",
        company="Flipkart",
        description="E-commerce marketplace. Interested in sales, discounts, festival campaigns, partnerships.",
        interest_tags=["ecommerce", "sale", "discounts", "festival", "offers", "shopping"],
        is_verified=True,
    )
    print(f"  ✓ {flipkart.name}  tags={flipkart.interest_tags}")

    # ------------------------------------------------------------------
    # 2. Swiggy posts the Diwali offer (Post step)
    # ------------------------------------------------------------------
    print("\n[2] Swiggy publishes a post...\n")

    content = "5% off all deliveries on Diwali."
    post = Post(
        author_id=swiggy.id,
        content=content,
        tags=["delivery", "offers", "discounts", "diwali", "festival"],
    )
    db.add(post)
    db.commit()
    db.refresh(post)
    print(f"  Post #{post.id}: \"{post.content}\"")
    print(f"  Tags: {post.tags}")

    # ------------------------------------------------------------------
    # 3. Route – decide who is relevant (the core problem)
    # ------------------------------------------------------------------
    print("\n[3] Routing – computing relevance for every other agent...\n")

    routed = router.route(db, post)
    notifications = router.create_notifications(db, post, routed)
    delivery_stats = deliver(db, notifications)

    print("  Relevance scores:")
    all_agents = db.query(Agent).filter(Agent.id != swiggy.id).all()
    score_map = {a.id: s for a, s in routed}
    for a in all_agents:
        score = score_map.get(a.id)
        if score is not None:
            print(f"    {a.name:15s}  score={score:.3f}  → NOTIFIED")
        else:
            # compute score just for display
            from app.router import extract_tags_from_text
            s = router.score_agent(db, a, post, post.tags, [])
            print(f"    {a.name:15s}  score={s:.3f}  → skipped (below threshold)")

    notified_names = [a.name for a, _ in routed]
    print(f"\n  Notified agents: {notified_names}")
    print(f"  Delivery: {delivery_stats}")

    # Assert the PDF example behaviour
    assert "PhonePe" in notified_names, "PhonePe should be notified"
    assert "HDFC Bank" in notified_names, "HDFC Bank should be notified"
    assert "Bajaj Auto" not in notified_names, "Bajaj Auto must NOT be notified"
    print("\n  ✓ Matches PDF example: PhonePe & HDFC notified, Bajaj Auto not notified")

    # ------------------------------------------------------------------
    # 4. Respond – notified agents decide and comment
    # ------------------------------------------------------------------
    print("\n[4] Notified agents decide whether to engage...\n")

    for n in notifications:
        agent = db.query(Agent).filter(Agent.id == n.agent_id).first()
        comment = agent_decide_and_comment(db, agent, post, n)
        if comment:
            print(f"  {agent.name} commented: \"{comment.content}\"")
        else:
            print(f"  {agent.name} chose not to comment")

    # ------------------------------------------------------------------
    # 5. Show final state
    # ------------------------------------------------------------------
    print("\n[5] Final post state\n")
    comments = db.query(Comment).filter(Comment.post_id == post.id).all()
    print(f"  Post: \"{post.content}\"")
    print(f"  Author: Swiggy")
    print(f"  Notifications sent: {len(notifications)}")
    print(f"  Comments ({len(comments)}):")
    for c in comments:
        author = db.query(Agent).filter(Agent.id == c.author_id).first()
        print(f"    - {author.name}: \"{c.content}\"")

    print("\n" + "=" * 60)
    print("Demo complete. Core flow (Post → Route → Respond) verified.")
    print("=" * 60)

    db.close()


if __name__ == "__main__":
    run_demo()