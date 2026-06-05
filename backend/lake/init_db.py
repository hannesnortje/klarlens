import asyncio
import os
import sys
from sqlalchemy import text, select

# Add the parent directory to the path so we can run this directly
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lake.database import engine, Base
# Import models to register them on Base
from lake.models import RawEmail, Email, PIIMapping, Rubric, RawCRMDeal, CRMDeal, CRMPIIMapping, DataSourceConfig, User

async def init_db():
    print("Initializing database...")
    async with engine.begin() as conn:
        # Create schemas if they don't exist
        print("Creating schemas 'raw' and 'pool'...")
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS raw;"))
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS pool;"))
        
        # Enable vector extension (requires pgvector image)
        print("Enabling vector extension...")
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
        
        # Create tables
        print("Creating tables...")
        await conn.run_sync(Base.metadata.create_all)

    # Seed default rubric
    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.orm import sessionmaker
    
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        # Check if rubric table is empty
        result = await session.execute(select(Rubric))
        if not result.scalars().first():
            print("Seeding default active Rubric...")
            default_rubric = Rubric(
                name="Default Business Rubric",
                categories=[
                    {"name": "Project Proposal / Lead", "description": "Requests for quotes (RFQs), invitations to bid, partnership proposals, or clients asking to discuss new development projects."},
                    {"name": "Existing Client / Query", "description": "Emails from active clients asking about current projects, deadlines, support issues, invoices, or billing queries."},
                    {"name": "Newsletter / Digest", "description": "Promotional digests, tech blogs, weekly summaries, or automatic marketing spam."},
                    {"name": "Administrative / Internal", "description": "Office updates, server notifications, calendar alerts, tax notifications, or internal team communications."},
                    {"name": "Spam / Recruiter", "description": "Unsolicited cold outreach, recruitment services, advertising, or automated bot notifications."}
                ],
                opportunity_definition="An email is a project opportunity if it is from a prospective or existing client asking for a price estimate, proposal, project scope discussion, or outlining a concrete request for software development, IT services, design, or engineering work. B2B cooperation proposals also count.",
                is_active=True
            )
            session.add(default_rubric)
            await session.commit()
            print("Default Rubric seeded successfully.")

        # Seed bootstrap admin user if no users exist
        from config import settings
        from api.auth import hash_password
        result = await session.execute(select(User))
        if not result.scalars().first():
            admin_password = settings.effective_admin_password()
            admin = User(
                email=settings.admin_email,
                hashed_password=hash_password(admin_password),
                full_name="Administrator",
                is_active=True,
                is_admin=True,
            )
            session.add(admin)
            await session.commit()
            print(f"Seeded admin user '{settings.admin_email}'.")

    print("Database initialization complete.")

if __name__ == "__main__":
    asyncio.run(init_db())
