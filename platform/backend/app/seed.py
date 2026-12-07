from datetime import datetime, timezone
from sqlalchemy.orm import Session

from .auth import hash_password
from .models import KnowledgeFact, User


OFFICIAL_TYCIA_FACTS = [
    ("TYCIA Foundation", "Education", "founding_year", "2011", "https://tyciafoundation.org/our-story.html"),
    ("TYCIA Foundation", "Education", "mission", "To contribute to building a nation where all people can gain equitable access to attain quality education, healthcare and livelihood opportunities, and where all the communities can realize their full potential and inequalities are minimized.", "https://tyciafoundation.org/"),
    ("Unnati", "Education", "program_scope", "Support in STEM (Science, Technology, Engineering, Mathematics) to young girls in Grades 10–12 across Delhi Government schools via academic support, learning materials, life-skills, career guidance, and scholarships.", "https://tyciafoundation.org/unnati.html"),
    ("1000 and You", "Education", "program_scope", "Supporting learning of children from Korku tribe and mainstreaming school dropouts back into the formal schooling system.", "https://tyciafoundation.org/education.html"),
    ("Digital Mountains", "Education", "program_scope", "Supporting rural Uttarakhand school (APV school) with 7 smart classrooms, projectors, tablets, and teacher trainings (80+ students and 7 teachers).", "https://tyciafoundation.org/digital-mount.html"),
    ("Pathshala", "Education", "program_scope", "Learning center offering experiential learning and tuition sessions to youth in Delhi.", "https://tyciafoundation.org/education.html"),
    ("Better Life Prison School", "Criminal Justice", "program_scope", "Contextualized literacy and academic learning for inmates in Delhi and Gurgaon prisons.", "https://tyciafoundation.org/criminal-justice.html"),
    ("Project Unlearn Fellowship", "Criminal Justice", "program_scope", "Sexual respect, addiction management, and civics training for inmates.", "https://tyciafoundation.org/criminal-justice.html"),
    ("Kunji", "Criminal Justice", "program_scope", "Rehabilitation hotline connecting recently released inmates to resources.", "https://tyciafoundation.org/criminal-justice.html"),
    ("Second Chance Fellowship", "Criminal Justice", "program_scope", "Incubator for changemakers in the criminal justice space.", "https://tyciafoundation.org/criminal-justice.html"),
    ("Leadership Collective", "Youth Leadership", "program_scope", "Leadership program in India for minority youth from nine countries.", "https://tyciafoundation.org/youth-leadership.html"),
    ("Pagdandi Yatra", "Youth Leadership", "program_scope", "Self-discovery and rural immersion program in the Satpura Forest, Madhya Pradesh.", "https://tyciafoundation.org/youth-leadership.html"),
    ("Samarth & Saksham", "Livelihoods", "program_scope", "Samarth provides business support for families who lost primary earners to COVID; Saksham rehabilitates street vendors of Delhi and Srinagar post-lockdown.", "https://tyciafoundation.org/livelihoods.html"),
]


def seed_initial_data(db: Session) -> None:
    if db.query(User).count() > 0:
        return

    now = datetime.now(timezone.utc)
    demo_pw = hash_password("Tycia@2026")

    admin = User(
        email="admin@tyciafoundation.org",
        full_name="Dr. Vikram Mehta",
        role="CHIEF_ADMIN",
        department="Technology & Governance",
        bio="Chief Admin managing platform technology, notifications, AI verification health, and team roles.",
        password_hash=demo_pw,
        is_verified=True,
        last_login_at=now,
    )
    content_admin = User(
        email="contentadmin@tyciafoundation.org",
        full_name="Meera Deshmukh",
        role="CONTENT_ADMIN",
        department="Editorial Publishing & Verification",
        bio="Content Admin holding final publication authority and managing published TYCIA stories.",
        password_hash=demo_pw,
        is_verified=True,
        last_login_at=now,
    )
    content = User(
        email="content@tyciafoundation.org",
        full_name="Priya Nair",
        role="CONTENT_TEAM",
        department="Editorial & Communications",
        bio="Content Team Lead reviewing grassroots field stories for voice, empathy, and accuracy.",
        password_hash=demo_pw,
        is_verified=True,
        last_login_at=now,
    )
    author = User(
        email="author@tyciafoundation.org",
        full_name="Ananya Sharma",
        role="AUTHOR",
        department="Education & Reform Programs",
        bio="Program Fellow documenting impact stories across TYCIA Foundation initiatives.",
        password_hash=demo_pw,
        is_verified=True,
        last_login_at=now,
    )
    reader = User(
        email="reader@tyciafoundation.org",
        full_name="Rohan Kapoor",
        role="READER",
        department="Community",
        bio="Public journal reader.",
        password_hash=demo_pw,
        is_verified=True,
        last_login_at=now,
    )
    db.add_all([admin, content_admin, content, author, reader])
    db.flush()

    for prog, pillar, key, val, ref in OFFICIAL_TYCIA_FACTS:
        db.add(KnowledgeFact(
            program_name=prog,
            pillar=pillar,
            fact_key=key,
            verified_value=val,
            source_reference=ref,
            updated_by_id=admin.id,
        ))
    db.commit()
