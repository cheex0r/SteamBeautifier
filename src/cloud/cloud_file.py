import dataclasses


class CloudError(Exception):
    """A problem with a single file. The sync carries on with the others."""


@dataclasses.dataclass
class CloudFile:
    version: str | None  # Changes whenever the content changes. None if it isn't known.
    modified: float | None = None  # When it was uploaded. None if the server sent no usable date.
    size: int | None = None
    hash: str | None = None  # Content hash, if it is known
    path: str = ''
    time: float = 0  # When the artwork was chosen, which can be long before the upload
    is_verified: bool = False  # False if it isn't certain what it is and when it was chosen, see CloudCatalog.verify
    possible: list = dataclasses.field(default_factory=list)  # [{'hash', 'timestamp'}] of what it can be
