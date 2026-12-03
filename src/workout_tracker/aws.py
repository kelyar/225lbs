import boto3

from workout_tracker.config import Settings


def get_boto3_client(service_name: str, settings: Settings):
    """Create a boto3 client configured with the active region and optional profile."""
    session_kwargs: dict[str, str] = {"region_name": settings.aws_region}
    if settings.aws_profile:
        session_kwargs["profile_name"] = settings.aws_profile
    session = boto3.Session(**session_kwargs)
    return session.client(service_name)
