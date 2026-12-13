"""Request- and task-scoped context variables replacing Flask thread-local globals."""

from contextvars import ContextVar
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..config import Config

current_db_var: ContextVar[Optional[Session]] = ContextVar("current_db", default=None)
current_user_var: ContextVar[Optional[Any]] = ContextVar("current_user", default=None)
app_config_var: ContextVar[Any] = ContextVar("app_config", default=Config)
