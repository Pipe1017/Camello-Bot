from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, Text, JSON, ForeignKey, create_engine
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import declarative_base, relationship, sessionmaker
from datetime import datetime

Base = declarative_base()


class Profile(Base):
    """Perfil de candidato con su CV y preferencias."""
    __tablename__ = "profiles"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    telegram_chat_id = Column(Integer, unique=True, nullable=False)
    
    cv_path = Column(String(500), nullable=True)
    cv_text = Column(Text, nullable=True)
    
    roles = Column(JSON, default=list)
    cities = Column(JSON, default=list)
    min_salary = Column(Integer, default=0)
    skills = Column(JSON, default=list)
    years_experience = Column(Integer, nullable=True)
    
    active = Column(Boolean, default=True)
    notifications_paused = Column(Boolean, default=False)
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    matches = relationship("Match", back_populates="profile", cascade="all, delete-orphan")
    
    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "telegram_chat_id": self.telegram_chat_id,
            "roles": self.roles,
            "cities": self.cities,
            "min_salary": self.min_salary,
            "skills": self.skills,
            "active": self.active,
        }


class Job(Base):
    """Oferta de trabajo scrapeada."""
    __tablename__ = "jobs"
    
    id = Column(Integer, primary_key=True, index=True)
    url = Column(String(1000), unique=True, nullable=False, index=True)
    url_hash = Column(String(64), unique=True, index=True)
    
    title = Column(String(500), nullable=False)
    company = Column(String(200), nullable=True)
    description = Column(Text, nullable=True)
    location = Column(String(200), nullable=True)
    
    salary_raw = Column(String(200), nullable=True)
    salary_min = Column(Integer, nullable=True)
    salary_max = Column(Integer, nullable=True)
    
    source = Column(String(50), nullable=False)
    posted_date = Column(DateTime, nullable=True)
    scraped_at = Column(DateTime, default=datetime.utcnow)
    
    matches = relationship("Match", back_populates="job", cascade="all, delete-orphan")


class Match(Base):
    """Relación entre un perfil y una oferta con evaluación IA."""
    __tablename__ = "matches"
    
    id = Column(Integer, primary_key=True, index=True)
    profile_id = Column(Integer, ForeignKey("profiles.id"), nullable=False)
    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=False)
    
    score = Column(Float, nullable=True)
    ai_analysis = Column(JSON, nullable=True)
    
    notified = Column(Boolean, default=False)
    notified_at = Column(DateTime, nullable=True)
    status = Column(String(20), default="pending")
    
    evaluated_at = Column(DateTime, default=datetime.utcnow)
    
    profile = relationship("Profile", back_populates="matches")
    job = relationship("Job", back_populates="matches")


class Database:
    def __init__(self, database_url: str):
        self.database_url = database_url
        self.engine = create_async_engine(database_url, echo=False, future=True)
        self.async_session = sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
    
    async def init_db(self):
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    
    async def get_session(self) -> AsyncSession:
        async with self.async_session() as session:
            yield session
