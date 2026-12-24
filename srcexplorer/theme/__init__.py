"""EXPLORE surface. The design system as data: tokens, a contrast self-check,
and a stylesheet.

``tokens`` holds every visual value (colors, spacing, type, motion) as frozen
dataclasses with a LIGHT and a DARK instance. ``contrast`` measures the token
pairs against WCAG 2.x and fails on any violation. ``qss`` turns a Tokens
instance into a Qt stylesheet and palette. ``gallery`` renders every control in
every state so the system can be judged from screenshots.

Why the split: a panel that knows a hex value has made a decision that belongs
here, and two panels making it independently disagree (UXRN D21, BRIEF §39).
"""
from .tokens import DARK, LIGHT, Density, Tokens

__all__ = ["DARK", "LIGHT", "Density", "Tokens"]
