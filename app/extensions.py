"""Shared non-HTTP extensions (APScheduler and declarative Base re-export)."""

from apscheduler.schedulers.background import BackgroundScheduler

from .core.database import Base

scheduler = BackgroundScheduler()

__all__ = ["Base", "scheduler"]
