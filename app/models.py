"""SQLAlchemy ORM models for NVLearn."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
    select,
    text,
)
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from .core.database import Base, get_active_db


class Note(Base):
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    html_content: Mapped[str] = mapped_column(Text, nullable=True, default=None)
    md_content: Mapped[str] = mapped_column(Text, nullable=True, default=None)
    in_bin: Mapped[bool] = mapped_column(Boolean, nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    meta_data: Mapped[Dict[str, Any]] = mapped_column(JSON)
    last_opened: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    mermaid_needs_conversion: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    password: Mapped[str] = mapped_column(String(1000), nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    note_ai_provider: Mapped[str] = mapped_column(
        String(20), nullable=False, default="gemini", server_default="gemini"
    )
    note_gemini_key_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    note_cf_account_id_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    note_cf_api_token_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    note_ai_model: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    note_oai_base_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    note_oai_key_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    router_ai_provider: Mapped[str] = mapped_column(
        String(20), nullable=False, default="gemini", server_default="gemini"
    )
    router_gemini_key_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    router_cf_account_id_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    router_cf_api_token_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    router_ai_model: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    router_oai_base_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    router_oai_key_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    auto_metadata_enabled: Mapped[Optional[bool]] = mapped_column(
        Boolean, nullable=True, default=True
    )
    custom_ai_instructions: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    default_practice_count: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, default=10
    )
    ai_request_timeout: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, default=180
    )
    ai_context_window: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, default=6000
    )
    break_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    break_interval_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=25, server_default=text("25")
    )
    break_duration_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    break_sound_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    is_admin: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True, default=False)
    notes = relationship("Note", backref="author", lazy=True)

    @property
    def is_authenticated(self) -> bool:
        """Return True for authenticated database User instances."""
        return True


class SystemConfig(Base):
    __tablename__ = "system_config"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    setup_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_separate_accounts: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    require_email_confirmation: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    smtp_email: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    smtp_app_password_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    @classmethod
    def get_config(cls, db: Optional[Session] = None) -> "SystemConfig":
        """Fetch singleton config row id=1, creating it safely for existing installs."""
        session = db or get_active_db()
        if session is None:
            raise RuntimeError("SystemConfig.get_config() requires an active DB session")
        cfg = session.get(cls, 1)
        if cfg is None:
            has_existing_users = (
                session.scalar(select(func.count(User.id))) or 0
            ) > 0
            cfg = cls(
                id=1,
                setup_completed=has_existing_users,
                allow_separate_accounts=has_existing_users,
                require_email_confirmation=True,
            )
            session.add(cfg)
            session.commit()
        return cfg


class Flashcard(Base):
    __tablename__ = "flashcards"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    card_data: Mapped[Dict[str, Any]] = mapped_column(JSON)
    is_saved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    incorrect_ratio: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class Quiz(Base):
    __tablename__ = "quizzes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, server_default="Untitled Quiz")
    quiz_data: Mapped[Dict[str, Any]] = mapped_column(JSON)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    is_saved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc)
    )
    tags: Mapped[List[str]] = mapped_column(JSON, nullable=True, default=list)
    attempts: Mapped[List["QuizAttempt"]] = relationship(
        "QuizAttempt", back_populates="quiz", cascade="all, delete-orphan"
    )


class QuizAttempt(Base):
    __tablename__ = "quiz_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("quizzes.id"), nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    correct_answers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    incorrect_answers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unanswered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc)
    )
    quiz: Mapped["Quiz"] = relationship("Quiz", back_populates="attempts")


class Diagram(Base):
    __tablename__ = "diagrams"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    diagram_data: Mapped[Text] = mapped_column(Text, nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    note_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("notes.id"), nullable=True, default=None
    )
    original_diagram_data: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, default=None
    )
    dirty_since: Mapped[datetime] = mapped_column(DateTime, default=None, nullable=True)


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New chat")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    messages = relationship(
        "ChatMessage",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ChatMessage.created_at",
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("chat_sessions.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # "user" | "assistant"
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc)
    )

    session = relationship("ChatSession", back_populates="messages")
