"""Push notifications: Telegram, Discord, e-mail (SMTP) and the terminal itself."""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from typing import TYPE_CHECKING

import requests

if TYPE_CHECKING:
    from ..services import Services

log = logging.getLogger(__name__)
CHANNELS = ("ui", "telegram", "discord", "email")


def configured_channels(s: "Services") -> list[str]:
    a = s.cfg.section("alerts")
    out = ["ui"]
    if a.get("telegram_bot_token") and a.get("telegram_chat_id"):
        out.append("telegram")
    if a.get("discord_webhook"):
        out.append("discord")
    if a.get("smtp_host") and a.get("email_to"):
        out.append("email")
    return out


def send(s: "Services", message: str, channels: list[str] | None = None, subject: str = "SN Desk alert",
         html: str | None = None, attachments: list[tuple[str, bytes, str]] | None = None) -> dict[str, str]:
    a = s.cfg.section("alerts")
    channels = channels or a.get("default_channels") or ["ui"]
    result: dict[str, str] = {}
    for ch in channels:
        try:
            if ch == "ui":
                s.bus.publish("alert", {"message": message, "subject": subject})
            elif ch == "telegram":
                r = requests.post(f"https://api.telegram.org/bot{a['telegram_bot_token']}/sendMessage", timeout=15,
                                  json={"chat_id": a["telegram_chat_id"], "text": f"{subject}\n{message}"[:4000],
                                        "disable_web_page_preview": True})
                r.raise_for_status()
            elif ch == "discord":
                r = requests.post(a["discord_webhook"], json={"content": f"**{subject}**\n{message}"[:1900]}, timeout=15)
                r.raise_for_status()
            elif ch == "email":
                msg = EmailMessage()
                msg["Subject"] = subject
                msg["From"] = a.get("email_from") or a.get("smtp_user")
                msg["To"] = a["email_to"]
                msg.set_content(message)
                if html:
                    msg.add_alternative(html, subtype="html")
                for name, data, mime in attachments or []:
                    maintype, subtype = mime.split("/", 1)
                    msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
                with smtplib.SMTP(a["smtp_host"], int(a.get("smtp_port", 587)), timeout=30) as smtp:
                    smtp.starttls()
                    if a.get("smtp_user"):
                        smtp.login(a["smtp_user"], a.get("smtp_password", ""))
                    smtp.send_message(msg)
            else:
                raise ValueError(f"unknown channel {ch}")
            result[ch] = "ok"
        except Exception as exc:
            log.warning("alert via %s failed: %s", ch, exc)
            result[ch] = f"error: {exc}"
    ok = all(v == "ok" for v in result.values())
    (s.feeds.ok if ok else s.feeds.fail)("alerts", *([] if ok else [str(result)]))
    return result
