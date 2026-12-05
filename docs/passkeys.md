# Fingerprint or face sign-in (passkeys), 5 Dec 2026

Sign in to Logos with the phone's fingerprint or face instead of typing the password: one touch, nothing to type.
It is off until two settings are made (below). With them unset, Logos behaves exactly as before.

## What it is

A passkey is a key pair the phone makes for this Logos and keeps behind its own fingerprint, face or screen-lock
check. Logos keeps the public half. To sign in, the phone signs a one-time challenge from Logos and Logos checks the
signature. Nothing secret is stored on the server and nothing travels that could be reused.

- **Each person, each device.** A passkey belongs to one account and is added on the device that will use it.
  A second person on their own phone adds their own.
- **The password stays.** It is needed to add the first passkey, and it is the way back in with a new or lost
  phone. Removing every passkey is allowed.
- **The same session.** A passkey sign-in starts the same session as a password one (7 days before signing in
  again, the same cookies). Other devices stay signed in.

## For people

- **The first time:** sign in with your password on your phone. Logos asks once, "Use your fingerprint next
  time?". Yes goes straight to the phone's own prompt. No is remembered on that device; you can still add it later.
- **Later:** Settings › Sign-in › **Add this device**. If you typed your password more than five minutes ago,
  it is asked once more.
- **Signing in:** the login page shows **Sign in with fingerprint or face** under the password form, on a
  device that has such a check.
- **On a device you added, the login page asks by itself** as it opens: the phone's fingerprint prompt comes
  up with nothing to tap first, and one touch signs you in. Closing the prompt leaves the password form. It does
  not ask in the half minute after you chose Sign out (or "Use password instead" at the app lock).
- **The app lock** ([app-lock.md](app-lock.md)): Logos can ask for the fingerprint each time it is opened on that device.
- **Settings › Sign-in** lists your devices (name, when added, when last used). A line opens it: rename, or
  remove. A removed device stops working at its next try; the login page tells it so.

## The app lock

Logos can also lock itself on a device and ask for the fingerprint (or a PIN code) when it is opened: see
[app-lock.md](app-lock.md). It is optional, off unless turned on, and a screen lock rather than a second factor.

## Setting it up (whoever manages Logos)

Add to `~/.logos/.env` and restart the dashboard:

```
LOGOS_PASSKEY_RP_ID=logos.example.org
LOGOS_PASSKEY_ORIGINS=https://logos.example.org
```

| Setting | What it is |
| --- | --- |
| `LOGOS_PASSKEY_RP_ID` | The name the passkeys are tied to: the host in the https address people open Logos on, or a parent of it. A host name only: no `https://`, no port, not an IP address. |
| `LOGOS_PASSKEY_ORIGINS` | The https addresses people open Logos on, comma separated. Each must be `https://` and on the name above or a host under it. |
| `LOGOS_PASSKEY_RP_NAME` | Optional: what the phone shows beside the passkey. `Logos` when unset. |

- **Read once, at start, from these settings only.** Never from the address a request claims to be for.
- **Wrong or half set:** the log says `passkeys: OFF, the password still works: <why>`, and passkeys stay off.
- **Two addresses, one passkey.** If the Calendar app has its own address ([calendar.md](calendar.md)), choose
  the part both share as the name and list both addresses:

  ```
  LOGOS_PASSKEY_RP_ID=example.org
  LOGOS_PASSKEY_ORIGINS=https://logos.example.org,https://calendar.example.org
  ```

  A passkey added on either then works on both. With the name set to one host only, the other host cannot use
  passkeys at all.
- **Https only.** A browser offers passkeys only on a secure page, so Logos must be reached over https with a
  certificate the phones trust. (`http://localhost` with the name `localhost` is accepted, for trying it on the
  machine itself.)

### If the address changes

Passkeys are tied to the name in `LOGOS_PASSKEY_RP_ID`. Change it and every passkey stops matching: phones no
longer offer them, and **everyone adds their device again**. Nobody is locked out: everyone signs in with their
password, then adds the device in Settings › Sign-in. The old rows stay listed there until removed.

Moving Logos to another host under the same name (when the name is a shared parent) changes nothing for anyone:
add the new address to `LOGOS_PASSKEY_ORIGINS`.

## Getting back in

- **New or lost phone:** sign in with the password, then add the new device. Remove the lost one in
  Settings › Sign-in (from any device).
- **Forgot the password too:** whoever manages Logos makes a reset link (People › the person › Reset password,
  [people.md](people.md)). A reset does not delete passkeys; the audit entry notes how many were kept.
- **"This device's fingerprint sign-in is not on an account here any more":** it was removed in Settings, or the
  account was removed. Sign in with the password.

## People removed and restored

Someone removed from People cannot sign in with a passkey from that moment (the account is checked at every
sign-in) and the sessions they had end. Their passkeys are kept with the account for the 30 days, so restoring them
brings the passkeys back. Deleting the account for good deletes them.

## What Logos checks

All by the `webauthn` library (py_webauthn, pinned in `pyproject.toml`); Logos parses none of it by hand:

- the page's address is one of `LOGOS_PASSKEY_ORIGINS`, and the passkey is for `LOGOS_PASSKEY_RP_ID`;
- the challenge is one Logos gave, less than five minutes ago, and not used before (a challenge is used up by
  any answer, right or wrong);
- the signature fits the public key kept for that passkey;
- the person was verified: the fingerprint, face or screen lock itself, not only a touch;
- the device's counter moved on since last time (a copy of a passkey falls behind and is refused).

Adding a passkey also needs a signed-in session whose password was typed in the last five minutes; Logos keeps that
note itself, per session, and does not take the page's word for it. At most 10 passkeys a person.

Sign-in tries are rate limited like password tries. Refused tries, additions and removals are in the audit log
(`passkey_refused`, `passkey_added`, `passkey_removed`); additions and removals also show under People › admin
actions.

## Phones

Android (Chrome) and iPhone (Safari, iOS 16 or later) both offer passkeys to an installed web app as well as in the
browser. Whether a given phone does so on your Logos address is proved by trying it: sign in with the password and
look for the offer.

## For developers

| | |
| --- | --- |
| Server | `gateway/auth/passkeys.py` (routes, checks, configuration), `gateway/auth/db.py` (`passkeys` table) |
| Pages | `gateway/html/login.html` (the button), `gateway/ui/passkey.js` (the browser calls), `gateway/ui/signin.js` (Settings › Sign-in, the offer) |
| Tests | `tests/gateway/test_passkeys.py` (a software authenticator: both happy paths and every refusal), `tests/ui/checks/passkeys.mjs` (a real browser with a virtual authenticator) |

| Route | Who | What |
| --- | --- | --- |
| `GET /auth/passkeys/status` | anyone | `{enabled}`: whether the login page shows the button |
| `POST /auth/passkeys/login/begin` | anyone | a challenge; no username is asked for |
| `POST /auth/passkeys/login/finish` `{handle, credential}` | anyone | checks it and starts the session |
| `GET /auth/passkeys` | signed in | my passkeys, and whether my password was typed lately |
| `POST /auth/passkeys/password` `{password}` | signed in | type the password again, to add one in the next minutes |
| `POST /auth/passkeys/register/begin` `{password?}` | signed in | options for the device; needs the password typed lately |
| `POST /auth/passkeys/register/finish` `{handle, credential, name?}` | signed in | checks it and keeps it |
| `PATCH /auth/passkeys/{id}` `{name}` | signed in | rename mine |
| `DELETE /auth/passkeys/{id}` | signed in | remove mine |

The app lock's routes and tables are in [app-lock.md](app-lock.md).
