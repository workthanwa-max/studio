"""Errors that are safe to translate at the command/API perimeter."""


class StudioError(Exception):
    """Base class for expected application failures."""


class ContractError(StudioError):
    """Project data violates its versioned contract or domain invariants."""


class ArtifactError(StudioError):
    """A render artifact cannot be safely recorded or reused."""
