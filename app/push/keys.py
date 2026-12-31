from app.core.config import Settings, vapid_public_key


def public_key(settings: Settings) -> str | None:
    """The key the browser subscribes with; None when the server cannot send push."""
    if not settings.vapid_private_key:
        return None
    try:
        return vapid_public_key(settings.vapid_private_key)
    except ValueError:
        return None
