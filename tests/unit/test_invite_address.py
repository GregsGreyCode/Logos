"""13 Dec, clean install: an invitation made through an SSH tunnel was http://localhost:18091/invite#…. The links handed
to people start with the install's own address when it has one (docs/people.md)."""
from gateway.people_api import public_address


def test_the_installs_own_address_first():
    assert public_address({"LOGOS_PUBLIC_URL": "https://logos.example.org/"}) == "https://logos.example.org"
    assert public_address({"LOGOS_PUBLIC_URL": "https://logos.example.org",
                           "LOGOS_PASSKEY_ORIGINS": "https://other.example.org"}) == "https://logos.example.org"


def test_else_the_first_https_passkey_origin():
    assert public_address({"LOGOS_PASSKEY_ORIGINS": "http://192.0.2.5:8091, https://logos.example.org"}) == "https://logos.example.org"


def test_none_or_unusable_leaves_it_to_the_page():
    assert public_address({}) == ""
    assert public_address({"LOGOS_PUBLIC_URL": "logos.example.org"}) == ""         # no scheme
    assert public_address({"LOGOS_PUBLIC_URL": "https://x.example.org/#a"}) == ""
