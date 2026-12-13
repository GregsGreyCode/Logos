"""The rules that fix what the 4 Dec evals found stay in the souls (re-run the evals after changing them).

mail_replies: the agent said "I'll send" though it can only draft. group_chat: the household agent answered
another agent's post and once named a private appointment. filing / nightly_tidy: no "## Sources", no
"Also known as:", a changed fact kept beside the old one, a same-named relative merged.
"""
from pathlib import Path

from gateway import mail_service as ms

REPO = Path(__file__).resolve().parents[2]
read = lambda p: (REPO / p).read_text()


def test_mail_rules_say_drafted_and_the_person_presses_send():
    mail = read("souls/_shared/mail.md")
    assert "I've drafted it" in mail and "Drafts to send" in mail and "press Send" not in mail and "send it when you're happy" in mail      # 11 Dec: nothing is sent from Logos
    assert '"I\'ll send"' in mail                               # named as a thing never to write
    on = ms.DRAFTS_HERE["on"]
    assert "Drafts to send" in on and "never that you will send it" in on


def test_household_stays_out_of_other_agents_posts_and_private_things():
    soul = read("souls/household/soul.md")
    assert "Never answer another agent's post" in soul
    assert "told you privately" in soul and "do not name it, hint at it" in soul


def test_brain_filing_rules():
    brain = read("souls/_shared/brain.md")
    for rule in ("## Sources", "Also known as:", "never add a second line beside it", "list `people/`"):
        assert rule in brain, rule


def test_nightly_tidy_never_merges_a_possible_relative():
    tidy = read("infra/agent-jobs/consolidate.md")
    assert "do NOT merge" in tidy and "topics/open-questions.md" in tidy and "Also known as:" in tidy


def test_every_email_an_agent_writes_goes_straight_into_drafts():
    """13 Dec: no "shown in the chat first, saved if asked": every email it writes is saved in Drafts at once (drafts
    are on unless the person turned them off), it says which Drafts folder and ends with the link to the mail app."""
    mail = " ".join(read("souls/_shared/mail.md").split())
    assert "save it with `mail_save_draft` at once: never show it in the chat first" in mail
    assert "End with the `open` link exactly as the tool gave it" in mail
    assert "after you showed a draft in the chat" not in mail
    assert '"I\'ll send"' in mail
    # 13 Dec: a change replaces its own earlier draft (``replaces``), and nothing else; refused, the old one stays.
    assert "with `replaces` set to your earlier draft's `draft` id" in mail and "the old one stays in their Drafts" in mail
    assert "Never use `replaces` on any other draft or email" in mail
    assert "straight away" in ms.DRAFTS_HERE["on"] and "turned saving drafts off" in ms.DRAFTS_HERE["off"]
