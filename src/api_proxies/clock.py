import time
from email.utils import parsedate_to_datetime


# Smaller differences come from the connection and from rounding
MIN_CLOCK_OFFSET = 60


def get_clock_offset(response, last_offset):
    """
    Returns how many seconds the clock of a server is ahead of the one of this device, or 0 if it is about the same.

    last_offset: Returned if the response has no date.
    """
    try:
        offset = parsedate_to_datetime(response.headers.get('Date')).timestamp() - time.time()
    except (TypeError, ValueError):
        return last_offset
    return offset if abs(offset) > MIN_CLOCK_OFFSET else 0
