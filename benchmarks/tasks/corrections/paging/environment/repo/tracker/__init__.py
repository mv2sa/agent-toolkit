"""Read projects from an issue tracker."""


class TrackerError(RuntimeError):
    """The tracker did not answer."""
