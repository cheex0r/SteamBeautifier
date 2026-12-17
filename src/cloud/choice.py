import dataclasses

# Art that the app downloaded itself counts as chosen at this time, so that any custom image wins against it
GENERIC_TIME = 1
# The smallest difference between two choices
TIME_STEP = 0.001


@dataclasses.dataclass(frozen=True)
class Choice:
    """Which image was chosen for an artwork, or that it was removed, and when. See docs/sync-rules.md."""
    time: float
    hash: str | None  # Content hash of the image. If it was removed: of the last one.
    is_removed: bool = False


    def is_newer_than(self, other):
        """If the times match, every device has to come to the same result."""
        return other is None or self._get_order() > other._get_order()


    def is_same_as(self, other):
        """True if both lead to the same image, whenever it was chosen."""
        return other is not None and self.is_removed == other.is_removed and (self.is_removed or self.hash == other.hash)


    def _get_order(self):
        return self.time, not self.is_removed, self.hash or ''
