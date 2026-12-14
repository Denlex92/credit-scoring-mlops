"""Deterministic routing for a two-variant scoring experiment."""

from hmac import digest


def assign_variant(subject, experiment, treatment_percent, key=""):
    if not subject or treatment_percent <= 0:
        return "control"
    hashed = digest(key.encode(), f"{experiment}:{subject}".encode(), "sha256")
    bucket = int.from_bytes(hashed[:8], "big") % 100
    return "treatment" if bucket < treatment_percent else "control"
