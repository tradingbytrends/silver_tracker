from config.settings import settings
from src.storage.database import Database


def create_notifier(db: Database):
    """Factory: returns Twilio or Vonage notifier based on MSG_PROVIDER setting."""
    if settings.MSG_PROVIDER == "twilio":
        from src.notifications.twilio_notifier import TwilioNotifier
        return TwilioNotifier(db)
    else:
        from src.notifications.vonage_notifier import VonageNotifier
        return VonageNotifier(db)
