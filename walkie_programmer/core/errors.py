"""The error the radio API raises on purpose: a stable code for the front end and a plain sentence for the user.

``str(e)`` is ``"[code] message"`` so a caller that only sees the text (Chaquopy's PyException) can split the
code off; ``e.code`` and ``e.message`` give the parts and ``e.args == (code, message)``.
"""
from __future__ import annotations


class UserError(Exception):
    """A refusal or failure the user should read; ``message`` comes from core/messages.py."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message)
        self.code = code
        self.message = message

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"
