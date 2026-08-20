"""
backend/email_service/email_service.py

Core email delivery service for TopperGrade.

Architecture
------------
EmailService
  ├── _render_html()        — Jinja2 HTML template → str
  ├── _generate_pdf()       — ReportLab PDF → bytes  (run in thread-pool)
  ├── _send_via_resend()    — Resend REST API (primary, async httpx)
  ├── _send_via_smtp()      — aiosmtplib SMTP (fallback)
  └── send()                — orchestrates render → PDF → primary → fallback

Settings loaded from environment variables via pydantic-settings so the
service is fully configurable without code changes.

Provider priority
-----------------
  1. Resend API  (if RESEND_API_KEY is set)
  2. SMTP        (if SMTP_HOST is set)
  3. Console log (development mode only — no real delivery)

PDF Generation
--------------
ReportLab is used (pure-Python, no system binaries required).
The PDF includes:
  • TopperGrade header with logo text
  • Student info block
  • Score summary (marks / percentage / grade)
  • AI feedback sections (strengths / weaknesses / suggestions)
  • Teacher comment

Note on the stdlib `email` package
-----------------------------------
This module was moved from `backend/email/` to `backend/email_service/` to
prevent the package directory name from shadowing Python's built-in `email`
stdlib package.  The imports below (`from email.mime.*`) now correctly resolve
to the stdlib rather than a project-local module.
"""

import asyncio
import io
import logging
from datetime import datetime, timezone
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Optional

import aiosmtplib
import httpx
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from schemas.email import EmailProvider, EmailTaskPayload

logger = logging.getLogger(__name__)

# ─── Settings ─────────────────────────────────────────────────────────────────

_TEMPLATES_DIR = Path(__file__).parent / "templates"


class EmailSettings(BaseSettings):
    """
    All email-related configuration loaded from environment variables.
    Set these in your .env file.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        populate_by_name=True,
        extra="ignore",
    )

    # Resend
    resend_api_key:     Optional[str]  = Field(default=None, alias="RESEND_API_KEY")
    resend_api_url:     str            = Field(default="https://api.resend.com/emails", alias="RESEND_API_URL")

    # SMTP fallback
    smtp_host:          Optional[str]  = Field(default=None,    alias="SMTP_HOST")
    smtp_port:          int            = Field(default=587,      alias="SMTP_PORT")
    smtp_username:      Optional[str]  = Field(default=None,    alias="SMTP_USERNAME")
    smtp_password:      Optional[str]  = Field(default=None,    alias="SMTP_PASSWORD")
    smtp_use_tls:       bool           = Field(default=True,    alias="SMTP_USE_TLS")

    # Sender identity
    email_from_address: str            = Field(default="noreply@toppergrade.com", alias="EMAIL_FROM_ADDRESS")
    email_from_name:    str            = Field(default="TopperGrade",              alias="EMAIL_FROM_NAME")

    # Feature flags
    email_dev_mode:     bool           = Field(default=False,   alias="EMAIL_DEV_MODE")


_settings = EmailSettings()

# ─── Jinja2 environment ───────────────────────────────────────────────────────

_jinja_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


# ═══════════════════════════════════════════════════════════════════════════════
# PDF GENERATION
# ═══════════════════════════════════════════════════════════════════════════════


def _generate_pdf_sync(payload: EmailTaskPayload) -> bytes:
    """
    Build a single-page A4 PDF result report using ReportLab.
    Called via asyncio.to_thread() to avoid blocking the event loop.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
    )

    styles   = getSampleStyleSheet()
    elements = []

    # ── Heading ───────────────────────────────────────────────────────────────
    title_style = ParagraphStyle(
        "title",
        parent=styles["Title"],
        fontSize=18,
        textColor=colors.HexColor("#4f46e5"),
        spaceAfter=2 * mm,
    )
    elements.append(Paragraph("TopperGrade", title_style))

    sub_style = ParagraphStyle(
        "sub",
        parent=styles["Normal"],
        fontSize=10,
        textColor=colors.HexColor("#6b7280"),
        spaceAfter=6 * mm,
    )
    elements.append(Paragraph("AI-Powered Answer Sheet Grading", sub_style))
    elements.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#e5e7eb")))
    elements.append(Spacer(1, 4 * mm))

    # ── Report title ──────────────────────────────────────────────────────────
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=14, spaceAfter=4 * mm)
    elements.append(Paragraph("Exam Result Report", h2))

    # ── Student info table ────────────────────────────────────────────────────
    info_rows = [
        ["Student Name",  payload.student_name],
        ["Exam",          payload.exam_name],
    ]
    if payload.roll_number:
        info_rows.append(["Roll Number", payload.roll_number])
    if payload.class_name:
        info_rows.append(["Class", payload.class_name])
    if payload.subject:
        info_rows.append(["Subject", payload.subject])
    if payload.exam_date:
        info_rows.append(["Exam Date", payload.exam_date])

    info_table = Table(
        info_rows,
        colWidths=[50 * mm, 120 * mm],
        hAlign="LEFT",
    )
    info_table.setStyle(TableStyle([
        ("FONTNAME",    (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTSIZE",    (0, 0), (-1, -1), 10),
        ("TEXTCOLOR",  (0, 0), (0, -1), colors.HexColor("#374151")),
        ("TEXTCOLOR",  (1, 0), (1, -1), colors.HexColor("#111827")),
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.HexColor("#f9fafb"), colors.white]),
        ("GRID",        (0, 0), (-1, -1), 0.5, colors.HexColor("#e5e7eb")),
        ("TOPPADDING",  (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(info_table)
    elements.append(Spacer(1, 6 * mm))

    # ── Score summary ─────────────────────────────────────────────────────────
    elements.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#e5e7eb")))
    elements.append(Spacer(1, 4 * mm))
    score_style = ParagraphStyle("score", parent=styles["Heading2"], fontSize=13, spaceAfter=4 * mm)
    elements.append(Paragraph("Score Summary", score_style))

    grade_color = {
        "A+": "#059669", "A": "#10b981", "B+": "#84cc16",
        "B":  "#eab308", "C": "#f97316", "D": "#ef4444", "F": "#dc2626",
    }.get(payload.grade, "#6b7280")

    score_rows = [
        ["Marks Obtained",  f"{payload.marks} / {payload.max_marks}"],
        ["Percentage",       f"{payload.percentage:.1f}%"],
        ["Grade",            payload.grade],
    ]
    score_table = Table(score_rows, colWidths=[60 * mm, 110 * mm], hAlign="LEFT")
    score_table.setStyle(TableStyle([
        ("FONTNAME",    (0, 0), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE",    (0, 0), (-1, -1), 11),
        ("TEXTCOLOR",  (1, 2), (1, 2), colors.HexColor(grade_color)),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eff6ff")),
        ("GRID",        (0, 0), (-1, -1), 0.5, colors.HexColor("#e5e7eb")),
        ("TOPPADDING",  (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(score_table)
    elements.append(Spacer(1, 6 * mm))

    # ── AI Feedback ───────────────────────────────────────────────────────────
    if any([payload.strengths, payload.weaknesses, payload.suggestions]):
        elements.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#e5e7eb")))
        elements.append(Spacer(1, 4 * mm))
        fb_title = ParagraphStyle("fbtitle", parent=styles["Heading2"], fontSize=13, spaceAfter=3 * mm)
        elements.append(Paragraph("AI Feedback", fb_title))

        section_style = ParagraphStyle(
            "section", parent=styles["Normal"], fontSize=10,
            textColor=colors.HexColor("#374151"), spaceAfter=1 * mm,
        )
        bullet_style = ParagraphStyle(
            "bullet", parent=styles["Normal"], fontSize=10,
            leftIndent=12, textColor=colors.HexColor("#111827"),
            spaceAfter=1 * mm,
        )

        def _add_section(title: str, items: list[str], color_hex: str) -> None:
            if not items:
                return
            sec_style = ParagraphStyle(
                f"sec_{title}", parent=section_style,
                textColor=colors.HexColor(color_hex),
                fontName="Helvetica-Bold",
                spaceBefore=3 * mm,
            )
            elements.append(Paragraph(title, sec_style))
            for item in items:
                elements.append(Paragraph(f"• {item}", bullet_style))

        _add_section("Strengths",              payload.strengths,   "#059669")
        _add_section("Weaknesses",             payload.weaknesses,  "#dc2626")
        _add_section("Suggestions to Improve", payload.suggestions, "#4f46e5")

    # ── Teacher comment ───────────────────────────────────────────────────────
    if payload.teacher_comment:
        elements.append(Spacer(1, 4 * mm))
        comment_style = ParagraphStyle(
            "comment", parent=styles["Normal"], fontSize=10,
            backColor=colors.HexColor("#eff6ff"),
            borderColor=colors.HexColor("#4f46e5"), borderWidth=1,
            borderPadding=6,
            textColor=colors.HexColor("#3730a3"),
            spaceAfter=4 * mm,
        )
        elements.append(Paragraph(f'<i>"{payload.teacher_comment}"</i>', comment_style))

    # ── Footer ────────────────────────────────────────────────────────────────
    elements.append(Spacer(1, 6 * mm))
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#e5e7eb")))
    footer_style = ParagraphStyle(
        "footer", parent=styles["Normal"], fontSize=8,
        textColor=colors.HexColor("#9ca3af"), spaceAfter=2 * mm,
        alignment=1,  # centered
    )
    generated_at = datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC")
    elements.append(Paragraph(
        f"Generated by TopperGrade · {generated_at}",
        footer_style,
    ))
    if payload.teacher_name:
        elements.append(Paragraph(f"Teacher: {payload.teacher_name}", footer_style))

    doc.build(elements)
    return buf.getvalue()


# ═══════════════════════════════════════════════════════════════════════════════
# EMAIL SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class EmailDeliveryError(Exception):
    """Raised when all configured providers fail."""


class EmailService:
    """
    Stateless email service — instantiate per send operation.

    Usage
    -----
        result = await EmailService().send(payload)
        # result = (provider_used, provider_message_id)
    """

    # ── HTML rendering ────────────────────────────────────────────────────────

    def _render_html(self, payload: EmailTaskPayload) -> str:
        template = _jinja_env.get_template("result_email.html")
        return template.render(
            student_name    = payload.student_name,
            roll_number     = payload.roll_number,
            class_name      = payload.class_name,
            exam_name       = payload.exam_name,
            subject         = payload.subject,
            exam_date       = payload.exam_date,
            marks           = payload.marks,
            max_marks       = payload.max_marks,
            percentage      = payload.percentage,
            grade           = payload.grade,
            strengths       = payload.strengths,
            weaknesses      = payload.weaknesses,
            suggestions     = payload.suggestions,
            teacher_comment = payload.teacher_comment,
            teacher_name    = payload.teacher_name,
            exam_context    = payload.exam_context,
            generated_at    = datetime.now(timezone.utc).strftime("%d %b %Y"),
        )

    # ── PDF generation ────────────────────────────────────────────────────────

    async def _generate_pdf(self, payload: EmailTaskPayload) -> bytes:
        return await asyncio.to_thread(_generate_pdf_sync, payload)

    # ── Subject line ──────────────────────────────────────────────────────────

    @staticmethod
    def _build_subject(payload: EmailTaskPayload) -> str:
        return f"[TopperGrade] Your Result — {payload.exam_name} | Grade: {payload.grade}"

    # ── Resend provider ───────────────────────────────────────────────────────

    async def _send_via_resend(
        self,
        payload:     EmailTaskPayload,
        html_body:   str,
        pdf_bytes:   Optional[bytes],
        subject:     str,
    ) -> str:
        """Returns the Resend message ID on success, raises on failure."""
        if not _settings.resend_api_key:
            raise RuntimeError("RESEND_API_KEY is not configured.")

        from_addr = f"{_settings.email_from_name} <{_settings.email_from_address}>"

        body: dict = {
            "from":    from_addr,
            "to":      [payload.student_email],
            "subject": subject,
            "html":    html_body,
        }
        if payload.reply_to:
            body["reply_to"] = payload.reply_to

        if pdf_bytes:
            import base64  # noqa: PLC0415
            filename = f"TopperGrade_Result_{payload.exam_name.replace(' ', '_')}.pdf"
            body["attachments"] = [{
                "filename":    filename,
                "content":     base64.b64encode(pdf_bytes).decode(),
                "content_type": "application/pdf",
            }]

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                _settings.resend_api_url,
                json=body,
                headers={
                    "Authorization": f"Bearer {_settings.resend_api_key}",
                    "Content-Type":  "application/json",
                },
            )

        if resp.status_code not in (200, 201):
            raise EmailDeliveryError(
                f"Resend API error {resp.status_code}: {resp.text[:300]}"
            )

        data = resp.json()
        return data.get("id", "")

    # ── SMTP fallback ─────────────────────────────────────────────────────────

    async def _send_via_smtp(
        self,
        payload:   EmailTaskPayload,
        html_body: str,
        pdf_bytes: Optional[bytes],
        subject:   str,
    ) -> str:
        """Returns an empty string as SMTP doesn't yield a message ID easily."""
        if not _settings.smtp_host:
            raise RuntimeError("SMTP_HOST is not configured.")

        msg = MIMEMultipart("mixed")
        msg["From"]    = f"{_settings.email_from_name} <{_settings.email_from_address}>"
        msg["To"]      = payload.student_email
        msg["Subject"] = subject
        if payload.reply_to:
            msg["Reply-To"] = payload.reply_to

        msg.attach(MIMEText(html_body, "html", "utf-8"))

        if pdf_bytes:
            filename = f"TopperGrade_Result_{payload.exam_name.replace(' ', '_')}.pdf"
            attachment = MIMEApplication(pdf_bytes, _subtype="pdf")
            attachment.add_header(
                "Content-Disposition", "attachment", filename=filename
            )
            msg.attach(attachment)

        await aiosmtplib.send(
            msg,
            hostname  = _settings.smtp_host,
            port      = _settings.smtp_port,
            username  = _settings.smtp_username or "",
            password  = _settings.smtp_password or "",
            use_tls   = _settings.smtp_use_tls,
            timeout   = 30,
        )
        return ""

    # ── Public entry point ────────────────────────────────────────────────────

    async def send(
        self,
        payload: EmailTaskPayload,
    ) -> tuple[EmailProvider, str]:
        """
        Render the email, optionally generate a PDF, then attempt delivery.

        Returns
        -------
        (provider_used, provider_message_id)

        Raises
        ------
        EmailDeliveryError — all configured providers failed.
        """
        subject  = self._build_subject(payload)
        html     = self._render_html(payload)
        pdf: Optional[bytes] = None

        if payload.attach_pdf:
            try:
                pdf = await self._generate_pdf(payload)
                logger.debug("PDF generated for %r (%d bytes)", payload.exam_name, len(pdf))
            except Exception as exc:
                logger.warning("PDF generation failed, sending without attachment: %s", exc)

        # ── Dev mode: log and exit ────────────────────────────────────────────
        if _settings.email_dev_mode:
            logger.info(
                "[DEV MODE] Would send email to=%r subject=%r (pdf=%s)",
                payload.student_email, subject, pdf is not None,
            )
            return EmailProvider.RESEND, "dev-mode-stub"

        errors: list[str] = []

        # ── Try Resend first ──────────────────────────────────────────────────
        if _settings.resend_api_key:
            try:
                msg_id = await self._send_via_resend(payload, html, pdf, subject)
                logger.info(
                    "Email sent via Resend to=%r exam=%r msg_id=%r",
                    payload.student_email, payload.exam_name, msg_id,
                )
                return EmailProvider.RESEND, msg_id
            except Exception as exc:
                errors.append(f"Resend: {exc}")
                logger.warning("Resend failed, trying SMTP fallback: %s", exc)

        # ── Fallback: SMTP ────────────────────────────────────────────────────
        if _settings.smtp_host:
            try:
                msg_id = await self._send_via_smtp(payload, html, pdf, subject)
                logger.info(
                    "Email sent via SMTP to=%r exam=%r",
                    payload.student_email, payload.exam_name,
                )
                return EmailProvider.SMTP, msg_id
            except Exception as exc:
                errors.append(f"SMTP: {exc}")
                logger.error("SMTP also failed: %s", exc)

        raise EmailDeliveryError(
            f"All email providers failed for {payload.student_email!r}. "
            f"Errors: {'; '.join(errors)}"
        )
