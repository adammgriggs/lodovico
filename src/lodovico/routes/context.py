"""Shared tools the route groups use: open a project, mark it changed, queue work."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class ServiceContext:
    """The few objects every route group needs from create_app()."""

    app: Any
    jobs: Any
    token: str
    fetcher_factory: Any
    project: Callable
    changed: Callable
    handle_for: Callable
    project_path: Callable
    remember: Callable
    state: Callable
    queue_thumbs: Callable
    pages_to_read: Callable
    queue_pyramid: Callable
    tile_dir: Callable
    queue_adapt: Callable
    host_ok: Callable
    cookie_ok: Callable
    ws_clients: set
