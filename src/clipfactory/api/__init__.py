"""HTTP over ``service.Factory``: JSON, live events, video by content id, and the dashboard. Nothing here decides anything."""
from .app import create_app

__all__ = ["create_app"]
