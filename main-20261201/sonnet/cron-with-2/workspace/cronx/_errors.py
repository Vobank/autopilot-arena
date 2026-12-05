"""Exception type for the library."""


class CronError(ValueError):
    """Invalid cron expression, or a search that cannot succeed."""
