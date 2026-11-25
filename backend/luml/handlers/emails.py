import asyncio
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import EmailStr
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import From, Mail

from luml.infra.observability import traced
from luml.schemas.organization import OwnershipTransfer
from luml.settings import config


class EmailHandler:
    _email_client = SendGridAPIClient(config.SENDGRID_API_KEY)
    _templates_dir = Path(__file__).resolve().parent.parent / "templates" / "emails"
    _html_templates = Environment(
        loader=FileSystemLoader(_templates_dir),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
    )
    _text_templates = Environment(
        loader=FileSystemLoader(_templates_dir),
        autoescape=False,
        undefined=StrictUndefined,
        trim_blocks=True,
    )

    def __init__(self, sender_email: EmailStr = config.SENDER_EMAIL) -> None:
        self.sender_email = sender_email

    async def _send(
        self, email: EmailStr, subject: str, template: str, **context: str
    ) -> None:
        text = self._text_templates.get_template(f"{template}.txt").render(**context)
        html = self._html_templates.get_template(f"{template}.html").render(**context)
        message = Mail(
            from_email=From(self.sender_email, "LUML"),
            to_emails=str(email),
            subject=subject,
            plain_text_content=text,
            html_content=html,
        )
        with traced("email send"):
            await asyncio.to_thread(self._email_client.send, message)

    async def send_activation_email(
        self, email: EmailStr, activation_link: str, name: str | None
    ) -> None:
        await self._send(
            email,
            "Confirm your email address",
            "activation",
            name=name or "",
            confirm_email_link=activation_link,
        )

    async def send_password_reset_email(
        self, email: EmailStr, reset_password_link: str, name: str | None
    ) -> None:
        await self._send(
            email,
            "Reset your LUML password",
            "password_reset",
            name=name or "",
            reset_password_link=reset_password_link,
        )

    async def send_email_change_confirmation(
        self, email: EmailStr, confirmation_link: str, name: str | None
    ) -> None:
        await self._send(
            email,
            "Confirm your new email address",
            "email_change_confirmation",
            name=name or "",
            confirm_email_change_link=confirmation_link,
        )

    async def send_email_changed_notice(
        self, email: EmailStr, masked_email: str, name: str | None
    ) -> None:
        await self._send(
            email,
            "Your LUML account email was changed",
            "email_changed_notice",
            name=name or "",
            new_email=masked_email,
        )

    async def send_organization_invite_email(
        self, email: EmailStr, sender: str, organization: str, link: str
    ) -> None:
        await self._send(
            email,
            f"You have been invited to join {organization or 'an organization'}",
            "organization_invite",
            invite_sender=sender,
            organization=organization or "",
            open_platform_link=link,
        )

    async def send_added_to_orbit_email(
        self, name: str, email: EmailStr, orbit: str, link: str
    ) -> None:
        await self._send(
            email,
            f"You have been added to {orbit or 'an orbit'}",
            "added_to_orbit",
            name=name or "",
            orbit=orbit or "",
            open_platform_link=link,
        )

    async def send_ownership_transfer_email(
        self, request: OwnershipTransfer, *, result: bool
    ) -> None:
        template = (
            config.TEMPLATE_ID_OWNERSHIP_TRANSFER_RESULT_EMAIL
            if result
            else config.TEMPLATE_ID_OWNERSHIP_TRANSFER_REQUEST_EMAIL
        )
        if not template:
            raise ValueError("Ownership transfer email template is not configured")
        message = Mail(
            from_email=self.sender_email,
            to_emails=request.sender_email if result else request.recipient_email,
        )
        message.template_id = template
        app_url = config.APP_URL
        if result:
            organization_url = f"{app_url}/organization/{request.organization_id}"
            message.dynamic_template_data = {
                "organization": request.organization_name,
                "recipient": request.recipient_email,
                "status": request.status,
                "open_platform_link": organization_url,
            }
        else:
            message.dynamic_template_data = {
                "invite_sender": request.sender_email,
                "organization": request.organization_name,
                "open_platform_link": f"{app_url}/invitations",
            }
        await asyncio.to_thread(self._email_client.send, message)
