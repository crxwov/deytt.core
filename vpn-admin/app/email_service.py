"""Сервис отправки проверочных кодов на Email."""

from __future__ import annotations

import asyncio
import json
import os
import re
import smtplib
import urllib.error
import urllib.request
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from typing import Optional

from app.logging_config import get_logger

logger = get_logger("email-service")

EMAIL_REGEX = re.compile(r"^[\w\.\+\-]+@[a-zA-Z0-9\.\-]+\.[a-zA-Z]{2,}$")


def is_valid_email(email: str) -> bool:
    if not email or len(email) > 254:
        return False
    return bool(EMAIL_REGEX.match(email.strip()))


def _get_smtp_config() -> tuple[str, int, str, str, str, bool, bool]:
    # Check app.config settings first (pydantic-settings loads .env)
    try:
        from app.config import settings
        if settings.smtp_host and settings.smtp_host != "localhost":
            return (
                settings.smtp_host,
                int(settings.smtp_port),
                settings.smtp_user.strip(),
                settings.smtp_pass.replace(" ", "").strip(),
                settings.smtp_from,
                bool(settings.smtp_use_tls),
                bool(settings.smtp_use_ssl),
            )
    except Exception:
        pass

    from pathlib import Path
    from dotenv import load_dotenv
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if env_file.is_file():
        load_dotenv(env_file)

    host = os.getenv("SMTP_HOST", "localhost")
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASS", "").replace(" ", "").strip()
    from_addr = os.getenv("SMTP_FROM", "deytt <noreply@deytt.space>")
    use_tls = os.getenv("SMTP_USE_TLS", "true").lower() in ("true", "1", "yes")
    use_ssl = os.getenv("SMTP_USE_SSL", "false").lower() in ("true", "1", "yes")
    return host, port, user, password, from_addr, use_tls, use_ssl


def _send_resend_http(api_key: str, from_addr: str, to_email: str, subject: str, text_body: str, html_body: str) -> bool:
    try:
        url = "https://api.resend.com/emails"
        payload = {
            "from": from_addr,
            "to": [to_email],
            "subject": subject,
            "html": html_body,
            "text": text_body,
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "deytt-mailer/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            if resp.status in (200, 201):
                logger.info("[EMAIL] Verification code successfully sent to %s via Resend API (HTTP %s)", to_email, resp.status)
                return True
    except Exception as exc:
        logger.warning("[EMAIL] Resend API failed (%s), falling back to SMTP", exc)
    return False


def _send_smtp_sync(to_email: str, subject: str, text_body: str, html_body: str) -> bool:
    host, port, user, password, from_addr, use_tls, use_ssl = _get_smtp_config()

    sender_name, sender_email = parseaddr(from_addr)
    if not sender_email:
        sender_email = user or "noreply@deytt.space"
    if not sender_name:
        sender_name = "deytt"

    domain = sender_email.split("@")[-1] if "@" in sender_email else "gmail.com"

    msg = MIMEMultipart("alternative")
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=domain)
    msg["Subject"] = Header(subject, "utf-8").encode()
    msg["From"] = formataddr((sender_name, sender_email))
    msg["To"] = to_email
    msg["Reply-To"] = sender_email
    msg["X-Priority"] = "1"
    msg["Priority"] = "urgent"
    msg["Importance"] = "high"
    msg["Auto-Submitted"] = "auto-generated"
    msg["Precedence"] = "bulk"

    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    try:
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=7) as server:
                if user and password:
                    server.login(user, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=7) as server:
                if use_tls:
                    server.starttls()
                if user and password:
                    server.login(user, password)
                server.send_message(msg)
        logger.info("[EMAIL] Verification code successfully sent to %s via %s:%s", to_email, host, port)
        return True
    except Exception as exc:
        logger.warning(
            "[EMAIL] SMTP send to %s via %s:%s failed (%s). Dev fallback: email code recorded in server logs.",
            to_email, host, port, exc,
        )
        return False


async def send_verification_code(email: str, code: str, purpose: str = "login") -> bool:
    """Отправляет 6-значный код подтверждения на email."""
    email_clean = email.strip().lower()
    if not is_valid_email(email_clean):
        return False

    if purpose == "link":
        subject = f"{code} — код для привязки почты к deytt"
        action_text = "привязки аккаунта telegram к вашей почте"
    else:
        subject = f"{code} — код для входа в deytt"
        action_text = "входа в личный кабинет deytt"

    text_body = (
        f"ваш проверочный код: {code}\n\n"
        f"код предназначен для {action_text} на сайте deytt.space.\n"
        f"срок действия кода — 15 минут. если вы не запрашивали его, просто проигнорируйте письмо.\n\n"
        f"команда deytt · https://deytt.space"
    )

    html_body = f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{subject}</title>
</head>
<body style="margin: 0; padding: 32px 12px; background-color: #000000; background-image: url('https://deytt.space/assets/cosmos-bg.jpg'); background-size: cover; background-position: center top; background-repeat: no-repeat; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #f1f5f9; -webkit-font-smoothing: antialiased;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
    <tr>
      <td align="center">
        <!-- Neutral LiquidGlass Card -->
        <div style="max-width: 400px; width: 100%; margin: 0 auto; background: rgba(18, 18, 20, 0.45); backdrop-filter: blur(24px); -webkit-backdrop-filter: blur(24px); border: 1px solid rgba(255, 255, 255, 0.14); border-radius: 20px; padding: 32px 28px 24px 28px; box-shadow: 0 24px 60px rgba(0, 0, 0, 0.9), inset 0 1px 0 rgba(255, 255, 255, 0.18); text-align: left;">
          <div style="margin-bottom: 20px;">
            <span style="display: inline-block; padding: 3px 10px; border-radius: 9999px; font-size: 11px; font-weight: 500; font-family: ui-monospace, Menlo, Consolas, monospace; background: rgba(255, 255, 255, 0.05); color: #cbd5e1; border: 1px solid rgba(255, 255, 255, 0.12); text-transform: lowercase;">
              ./d · deytt
            </span>
          </div>
          <h1 style="font-size: 20px; font-weight: 500; margin: 0 0 8px 0; color: #ffffff; letter-spacing: -0.02em; line-height: 1.3; text-transform: lowercase;">
            код подтверждения
          </h1>
          <p style="font-size: 13px; line-height: 1.5; color: #94a3b8; margin: 0 0 24px 0; text-transform: lowercase;">
            используйте этот одноразовый код для {action_text}:
          </p>
          <div style="background: rgba(255, 255, 255, 0.04); backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px); border: 1px solid rgba(255, 255, 255, 0.12); border-radius: 14px; padding: 18px 12px; text-align: center; margin: 0 0 8px 0; box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.1);">
            <div style="line-height: 1;">
              <span style="display: inline-block; font-family: ui-monospace, 'SF Pro Mono', 'Segoe UI Mono', Menlo, Monaco, Consolas, monospace; font-size: 38px; font-weight: 600; color: #ffffff; letter-spacing: 9px; margin-left: 9px; user-select: all; -webkit-user-select: all;">{code}</span>
            </div>
          </div>
          <div style="text-align: center; font-size: 11px; color: #64748b; font-family: ui-monospace, Menlo, monospace; margin: 0 0 24px 0; text-transform: lowercase;">
            нажмите дважды, чтобы скопировать
          </div>
          <div style="border-top: 1px solid rgba(255, 255, 255, 0.08); padding-top: 16px;">
            <p style="font-size: 11px; line-height: 1.5; color: #64748b; margin: 0 0 10px 0; text-transform: lowercase;">
              код действует 15 минут. если вы не запрашивали его, просто проигнорируйте письмо.
            </p>
            <div style="font-size: 11px; color: #475569; font-family: ui-monospace, Menlo, monospace; text-transform: lowercase;">
              deytt · интернет без замедлений и компромиссов
            </div>
          </div>
        </div>
      </td>
    </tr>
  </table>
</body>
</html>"""

    # Логируем код на уровне INFO для надежности / dev-режима
    logger.info("[VERIFICATION CODE] Code for %s (%s): %s", email_clean, purpose, code)

    _host, _port, _user, password, from_addr, _use_tls, _use_ssl = _get_smtp_config()
    resend_key = os.getenv("RESEND_API_KEY", "").strip()
    try:
        from app.config import settings
        if getattr(settings, "resend_api_key", ""):
            resend_key = settings.resend_api_key.strip()
    except Exception:
        pass

    if not resend_key and password.startswith("re_"):
        resend_key = password

    # 1. Приоритетная сверхбыстрая отправка через Resend HTTP API (~150ms)
    if resend_key:
        ok = await asyncio.to_thread(_send_resend_http, resend_key, from_addr, email_clean, subject, text_body, html_body)
        if ok:
            return True

    # 2. Надежный fallback через SMTP
    sent = await asyncio.to_thread(_send_smtp_sync, email_clean, subject, text_body, html_body)
    return sent
