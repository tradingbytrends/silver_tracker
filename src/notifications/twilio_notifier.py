from datetime import datetime, timezone

from logzero import logger
from twilio.rest import Client

from config.settings import settings
from src.storage.database import Database


class TwilioNotifier:
    """Sends silver price alerts via Twilio (SMS or WhatsApp)."""

    def __init__(self, db: Database) -> None:
        if settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN:
            self._client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
        else:
            self._client = None
            logger.warning("Twilio credentials not set — notifications disabled")
        self._db = db
        self._debug = settings.DEBUG_PROCESSOR
        self._is_whatsapp = settings.MSG_TYPE == "whatsapp"

    def _log(self, msg: str, *args) -> None:
        if self._debug:
            logger.info(msg, *args)

    def _get_from(self) -> str:
        if self._is_whatsapp:
            return settings.TWILIO_FROM_WHATSAPP
        return settings.TWILIO_FROM_SMS

    def _format_recipient(self, number: str) -> str:
        if self._is_whatsapp and not number.startswith("whatsapp:"):
            return f"whatsapp:{number}"
        return number

    def format_patterns(self, patterns: dict) -> str:
        lines = ["Silver AVWAP Pattern Alert"]
        if patterns["sale_pattern"]:
            lines.append("\nSALE Pattern Detected")
            # for ma_a, ma_b, val_a, val_b, diff in patterns["sale_pairs"]:
            #     lines.append(f"  {ma_a} & {ma_b} converging at Rs{val_a:,.2f} / Rs{val_b:,.2f} (diff {diff}%)")
        if patterns["buy_pattern"]:
            lines.append("\nBUY Pattern Detected")
            # for ma_a, ma_b, val_a, val_b, diff in patterns["buy_pairs"]:
            #     lines.append(f"  {ma_a} & {ma_b} converging at Rs{val_a:,.2f} / Rs{val_b:,.2f} (diff {diff}%)")
        if not patterns["sale_pattern"] and not patterns["buy_pattern"]:
            lines.append("No convergence patterns detected.")
        return "\n".join(lines)

    def send_text(self, text: str) -> bool:
        """Send a plain text message to all recipients."""
        if not self._client:
            logger.warning("Notification skipped — Twilio credentials not configured")
            return False
        if not settings.NOTIFY_TO:
            logger.warning("No recipient numbers configured in NOTIFY_TO")
            return False
        for recipient in settings.NOTIFY_TO:
            try:
                self._client.messages.create(
                    body=text,
                    from_=self._get_from(),
                    to=self._format_recipient(recipient),
                )
                logger.info("Sent text to %s", recipient)
            except Exception as exc:
                logger.error("Send text to %s failed: %s", recipient, exc)
        return True

    def send_patterns(self, patterns: dict) -> bool:
        self._log("[Notifier] Received patterns — sale=%s, buy=%s", patterns["sale_pattern"], patterns["buy_pattern"])

        if not self._client:
            logger.warning("Notification skipped — Twilio credentials not configured")
            return False

        message = self.format_patterns(patterns)
        self._log("[Notifier] Message to send:\n%s", message)

        if not patterns["sale_pattern"] and not patterns["buy_pattern"]:
            self._log("[Notifier] No convergence patterns — skipping send")
            return False

        if not settings.NOTIFY_TO:
            logger.warning("No recipient numbers configured in NOTIFY_TO")
            return False

        self._log("[Notifier] Sending via Twilio %s to %d recipients", settings.MSG_TYPE, len(settings.NOTIFY_TO))

        success = False
        for recipient in settings.NOTIFY_TO:
            try:
                msg = self._client.messages.create(
                    body=message,
                    from_=self._get_from(),
                    to=self._format_recipient(recipient),
                )
                self._log("[Notifier] Sent to %s — SID=%s", recipient, msg.sid)
                logger.info("Twilio %s sent to %s: SID=%s", settings.MSG_TYPE, recipient, msg.sid)
                success = True
            except Exception as exc:
                self._log("[Notifier] Send to %s failed — %s", recipient, exc)
                logger.error("Twilio %s to %s failed: %s", settings.MSG_TYPE, recipient, exc)

        self._db.log_notification({
            "sent_at": datetime.now(timezone.utc),
            "price": 0.0,
            "price_change": None,
            "price_change_pct": None,
            "message": message,
            "status": "sent" if success else "failed",
        })
        return success
