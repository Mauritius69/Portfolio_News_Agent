from __future__ import annotations

import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from src.config import AppConfig

logger = logging.getLogger(__name__)


def send_email(
    *,
    subject: str,
    html_body: str,
    text_body: str,
    config: AppConfig,
) -> None:
    """Send a multipart HTML + plain-text email via SMTP (STARTTLS or SSL)."""
    missing = []
    if not config.smtp_host:
        missing.append("SMTP_HOST")
    if not config.smtp_username:
        missing.append("SMTP_USERNAME")
    if not config.smtp_password:
        missing.append("SMTP_PASSWORD")
    if not config.email_from:
        missing.append("EMAIL_FROM")
    if not config.email_to:
        missing.append("EMAIL_TO")
    if missing:
        raise ValueError(f"Missing SMTP email configuration: {', '.join(missing)}")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = config.email_from
    msg["To"] = ", ".join(config.email_to)
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    logger.info(
        "Sending email '%s' to %s via %s:%d...",
        subject,
        ", ".join(config.email_to),
        config.smtp_host,
        config.smtp_port,
    )

    if config.smtp_port == 465:
        with smtplib.SMTP_SSL(config.smtp_host, config.smtp_port, timeout=30) as server:
            server.login(config.smtp_username, config.smtp_password)
            server.sendmail(config.email_from, config.email_to, msg.as_string())
    else:
        with smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(config.smtp_username, config.smtp_password)
            server.sendmail(config.email_from, config.email_to, msg.as_string())

    logger.info("Email sent successfully.")
