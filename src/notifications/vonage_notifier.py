from datetime import datetime, timezone

from logzero import logger
from vonage import Vonage, Auth
from vonage_sms import SmsMessage

from config.settings import settings
from src.storage.database import Database


class VonageNotifier:
    """Sends silver price alerts via Vonage (SMS or WhatsApp)."""

    def __init__(self, db: Database) -> None:
        if settings.VONAGE_API_KEY and settings.VONAGE_API_SECRET:
            self._client = Vonage(Auth(
                api_key=settings.VONAGE_API_KEY,
                api_secret=settings.VONAGE_API_SECRET,
            ))
        else:
            self._client = None
            logger.warning("Vonage credentials not set — notifications disabled")
        self._db = db
        self._debug = settings.DEBUG_PROCESSOR
        self._is_whatsapp = settings.MSG_TYPE == "whatsapp"

    def _log(self, msg: str, *args) -> None:
        if self._debug:
            logger.info(msg, *args)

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

    def _send_sms(self, recipient: str, message: str) -> bool:
        resp = self._client.sms.send(SmsMessage(
            to=recipient.replace("+", ""),
            from_=settings.VONAGE_FROM,
            text=message,
        ))
        if resp.messages[0].status == "0":
            self._log("[Notifier] SMS sent to %s — ID=%s", recipient, resp.messages[0].message_id)
            logger.info("Vonage SMS sent to %s: ID=%s", recipient, resp.messages[0].message_id)
            return True
        else:
            self._log("[Notifier] Vonage SMS error for %s — %s", recipient, resp.messages[0].error_text)
            logger.error("Vonage SMS to %s failed: %s", recipient, resp.messages[0].error_text)
            return False

    def _send_whatsapp(self, recipient: str, message: str) -> bool:
        import requests
        url = "https://messages-sandbox.nexmo.com/v0.1/messages"
        payload = {
            "from": {"type": "whatsapp", "number": settings.VONAGE_WHATSAPP_NUMBER.replace("+", "")},
            "to": {"type": "whatsapp", "number": recipient.replace("+", "")},
            "message": {"content": {"type": "text", "text": message}},
        }
        resp = requests.post(
            url, json=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            auth=(settings.VONAGE_API_KEY, settings.VONAGE_API_SECRET),
        )
        if resp.status_code in (200, 202):
            msg_uuid = resp.json().get("message_uuid", "")
            self._log("[Notifier] WhatsApp sent to %s — UUID=%s", recipient, msg_uuid)
            logger.info("Vonage WhatsApp sent to %s: UUID=%s", recipient, msg_uuid)
            return True
        else:
            self._log("[Notifier] Vonage WhatsApp error for %s — %s", recipient, resp.text)
            logger.error("Vonage WhatsApp to %s failed: %s", recipient, resp.text)
            return False

    def send_text(self, text: str) -> bool:
        """Send a plain text message to all recipients."""
        if not self._client:
            logger.warning("Notification skipped — Vonage credentials not configured")
            return False
        if not settings.NOTIFY_TO:
            logger.warning("No recipient numbers configured in NOTIFY_TO")
            return False
        for recipient in settings.NOTIFY_TO:
            try:
                if self._is_whatsapp:
                    self._send_whatsapp(recipient, text)
                else:
                    self._send_sms(recipient, text)
            except Exception as exc:
                logger.error("Send text to %s failed: %s", recipient, exc)
        return True

    def send_patterns(self, patterns: dict) -> bool:
        self._log("[Notifier] Received patterns — sale=%s, buy=%s", patterns["sale_pattern"], patterns["buy_pattern"])

        if not self._client:
            logger.warning("Notification skipped — Vonage credentials not configured")
            return False

        message = self.format_patterns(patterns)
        self._log("[Notifier] Message to send:\n%s", message)

        # if not patterns["sale_pattern"] and not patterns["buy_pattern"]:
        #     self._log("[Notifier] No convergence patterns — skipping send")
        #     return False

        if not settings.NOTIFY_TO:
            logger.warning("No recipient numbers configured in NOTIFY_TO")
            return False

        self._log("[Notifier] Sending via Vonage %s to %d recipients", settings.MSG_TYPE, len(settings.NOTIFY_TO))

        success = False
        for recipient in settings.NOTIFY_TO:
            try:
                if self._is_whatsapp:
                    sent = self._send_whatsapp(recipient, message)
                else:
                    sent = self._send_sms(recipient, message)
                if sent:
                    success = True
            except Exception as exc:
                self._log("[Notifier] Send to %s failed — %s", recipient, exc)
                logger.error("Vonage %s to %s failed: %s", settings.MSG_TYPE, recipient, exc)

        self._db.log_notification({
            "sent_at": datetime.now(timezone.utc),
            "price": 0.0,
            "price_change": None,
            "price_change_pct": None,
            "message": message,
            "status": "sent" if success else "failed",
        })
        return success
