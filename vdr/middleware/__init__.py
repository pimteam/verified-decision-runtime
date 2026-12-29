"""Middleware wrappers for integrating VDR with Python agent tools."""

from vdr.middleware.guard import GuardViolationError, guard

__all__ = [
    "GuardViolationError",
    "guard",
]
