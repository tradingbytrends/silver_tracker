from datetime import datetime, timezone

from logzero import logger
from twilio.rest import Client

from config.settings import settings
from src.storage.database import Database


class WhatsAppNotifier:
    """Sends silver price alerts via Twilio WhatsApp API."""

    def __init__(self, db: Database) -> None:
        if settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN:
            self._client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
        else:
            self._client = None
            logger.warning("Twilio credentials not set — WhatsApp notifications disabled")
        self._db = db
        self._debug = settings.DEBUG_PROCESSOR

    def _log(self, msg: str, *args) -> None:
        if self._debug:
            logger.info(msg, *args)

    def format_patterns(self, patterns: dict) -> str:
        """Format detected patterns into a WhatsApp-friendly message."""
        lines = ["*Silver AVWAP Pattern Alert*"]
        if patterns["sale_pattern"]:
            lines.append("\n🔴 *SALE Pattern Detected*")
            for ma_a, ma_b, val_a, val_b, diff in patterns["sale_pairs"]:
                lines.append(f"  {ma_a} & {ma_b} converging at ₹{val_a:,.2f} / ₹{val_b:,.2f} (diff {diff}%)")
        if patterns["buy_pattern"]:
            lines.append("\n🟢 *BUY Pattern Detected*")
            for ma_a, ma_b, val_a, val_b, diff in patterns["buy_pairs"]:
                lines.append(f"  {ma_a} & {ma_b} converging at ₹{val_a:,.2f} / ₹{val_b:,.2f} (diff {diff}%)")
        if not patterns["sale_pattern"] and not patterns["buy_pattern"]:
            lines.append("No convergence patterns detected.")
        return "\n".join(lines)

    def send_patterns(self, patterns: dict) -> bool:
        """Format and send pattern alert via WhatsApp."""
        self._log("[Notifier] Received patterns — sale=%s, buy=%s", patterns["sale_pattern"], patterns["buy_pattern"])              

        if not self._client:
            logger.warning("WhatsApp skipped — Twilio credentials not configured")
            return False

        message = self.format_patterns(patterns)
        self._log("[Notifier] Message to send:\n%s", message)

        if not patterns["sale_pattern"] and not patterns["buy_pattern"]:
            self._log("[Notifier] No convergence patterns — skipping WhatsApp send")
            return False

        try:
            msg = self._client.messages.create(
                body=message,
                from_=settings.TWILIO_WHATSAPP_FROM,
                to=settings.WHATSAPP_TO,
            )
            self._log("[Notifier] WhatsApp sent successfully — SID=%s", msg.sid)
            logger.info("WhatsApp notification sent: SID=%s", msg.sid)

            self._db.log_notification({
                "sent_at": datetime.now(timezone.utc),
                "price": 0.0,
                "price_change": None,
                "price_change_pct": None,
                "message": message,
                "status": "sent",
            })
            return True

        except Exception as exc:
            self._log("[Notifier] WhatsApp send failed — %s", exc)
            logger.error("WhatsApp send failed: %s", exc)
            self._db.log_notification({
                "sent_at": datetime.now(timezone.utc),
                "price": 0.0,
                "price_change": None,
                "price_change_pct": None,
                "message": message,
                "status": f"failed: {exc}",
            })
            return False
