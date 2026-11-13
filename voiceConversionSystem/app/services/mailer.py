import smtplib
from email.message import EmailMessage

from app.core.config import get_settings
from app.core.errors import AppError


def send_password_reset(email: str, token: str) -> None:
    settings = get_settings()
    if not settings.smtp_host or not settings.smtp_from:
        raise AppError(
            503,
            "EMAIL_NOT_CONFIGURED",
            "Password reset delivery is unavailable because email is not configured.",
        )
    url = f"{settings.password_reset_url}?token={token}"
    message = EmailMessage()
    message["Subject"] = "Reset your VoiceForge password"
    message["From"] = settings.smtp_from
    message["To"] = email
    message.set_content(
        "A password reset was requested for your VoiceForge account.\n\n"
        f"Use this one-time link within {settings.reset_token_minutes} minutes:\n{url}\n\n"
        "If you did not request this change, you can ignore this message."
    )
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            if settings.smtp_starttls:
                smtp.starttls()
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password or "")
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        raise AppError(503, "EMAIL_DELIVERY_FAILED", "Password reset email could not be delivered.") from exc
