import asyncio
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import EmailStr
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail

from luml.infra.observability import traced
from luml.settings import config

EMAIL_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "emails"


class EmailHandler:
    _email_client = SendGridAPIClient(config.SENDGRID_API_KEY)
    _html_templates = Environment(
        loader=FileSystemLoader(EMAIL_TEMPLATES_DIR),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
    )
    _text_templates = Environment(
        loader=FileSystemLoader(EMAIL_TEMPLATES_DIR),
        autoescape=False,
        undefined=StrictUndefined,
        trim_blocks=True,
    )

    def __init__(self, sender_email: EmailStr = config.SENDER_EMAIL) -> None:
        self.sender_email = sender_email

    def _message(
        self, email: EmailStr, subject: str, template: str, **context: str
    ) -> Mail:
        plain_text_content = self._text_templates.get_template(
            f"{template}.txt"
        ).render(**context)
        html_content = self._html_templates.get_template(f"{template}.html").render(
            **context
        )
        return Mail(
            from_email=self.sender_email,
            to_emails=str(email),
            subject=subject,
            plain_text_content=plain_text_content,
            html_content=html_content,
        )

    async def _send(self, message: Mail) -> None:
        with traced("email send"):
            await asyncio.to_thread(self._email_client.send, message)

    async def send_activation_email(
        self, email: EmailStr, activation_link: str, name: str | None
    ) -> None:
        await self._send(
            self._message(
                email,
                "Confirm your email address for LUML",
                "activation",
                name=name or "",
                confirm_email_link=activation_link,
            )
        )

    async def send_password_reset_email(
        self, email: EmailStr, reset_password_link: str, name: str | None
    ) -> None:
        await self._send(
            self._message(
                email,
                "Reset your LUML password",
                "password_reset",
                name=name or "",
                reset_password_link=reset_password_link,
            )
        )

    async def send_organization_invite_email(
        self, email: EmailStr, sender: str, organization: str, link: str
    ) -> None:
        await self._send(
            self._message(
                email,
                f"You have been invited to join {organization or 'an organization'}"
                " on LUML",
                "organization_invite",
                invite_sender=sender or "",
                organization=organization or "",
                open_platform_link=link,
            )
        )

    async def send_added_to_orbit_email(
        self, name: str, email: EmailStr, orbit: str, link: str
    ) -> None:
        await self._send(
            self._message(
                email,
                f"You have been added to {orbit or 'an orbit'} on LUML",
                "added_to_orbit",
                name=name or "",
                orbit=orbit or "",
                open_platform_link=link,
            )
        )
