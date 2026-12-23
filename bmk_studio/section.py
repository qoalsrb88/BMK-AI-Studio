"""Collapsible panel section backed by the modern CollapsibleCard surface."""
from .ui.widgets import CollapsibleCard


class Section(CollapsibleCard):
    """기존 Section API(`key`, `title`, `expanded`, `toggled`, `set_expanded`, `add`)를 카드 스타일로 제공합니다."""

    def __init__(self, key, title, expanded=True, summary='', variant='default', parent=None):
        super().__init__(key, title, expanded=expanded, summary=summary, variant=variant, parent=parent)
