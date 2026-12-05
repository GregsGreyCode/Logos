"""The shared soul texts say what the code does (5 Dec docs pass): who approves homelab changes and gets
the alerts, that only the person sends a drafted email, and the list title limit."""
from pathlib import Path

from gateway import house_service, mail_service

SHARED = Path(__file__).resolve().parents[2] / "souls" / "_shared"


def text(name: str) -> str:
    return " ".join((SHARED / name).read_text().split())


def test_list_title_limit_matches_the_service():
    assert f"at most {house_service.TITLE_MAX} characters" in text("lists.md")


def test_mail_says_the_person_sends_not_nobody():
    soul = text("mail.md")
    assert "sends nothing" not in soul and "Drafts to send" in soul
    assert "never sends email" not in mail_service.DRAFT_NOTE
    assert "You can never send email" in mail_service.DRAFT_NOTE and "only your person sends" in mail_service.DRAFT_NOTE


def test_homelab_and_alerts_name_whoever_manages_logos():
    for name in ("homelab.md", "alerts.md"):
        soul = text(name)
        assert "Household Admin" not in soul and "whoever manages Logos" in soul, name


def test_no_dropped_chat_app_in_souls():
    for page in SHARED.parent.rglob("*.md"):
        assert "Element X" not in page.read_text(), page
