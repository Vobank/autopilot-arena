"""Exception type for cronx."""


class CronError(ValueError):
    """Invalid cron expression, or a search that cannot be satisfied."""
