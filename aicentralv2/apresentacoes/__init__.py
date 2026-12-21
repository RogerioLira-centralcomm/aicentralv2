"""Apresentações interativas com link público (substituem PDF e Google Slides).

Cada apresentação é uma página em /connect/a/<slug>, medida pela Super Tag. Padrão de construção na skill do
projeto: .claude/skills/apresentacao-interativa/SKILL.md
"""

from .routes import bp

__all__ = ["bp"]
