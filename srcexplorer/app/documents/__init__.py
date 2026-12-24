"""EXPLORE surface. One module per node kind; ``registry`` maps kind →
factory."""
from .base import DocumentContext, Page, Verb, action_for
from .registry import (document_for, has, install_defaults,
                       register, registered_kinds)

__all__ = ["DocumentContext", "Page", "Verb", "action_for", "document_for",
           "has", "install_defaults", "register",
           "registered_kinds"]
