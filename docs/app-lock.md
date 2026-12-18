# The app lock

Logos can lock itself on a device: with the lock on, it shows nothing of yours on that device until you unlock it
with the device's fingerprint or face, or with a PIN code you choose. It is optional and off unless you turn it on.

**It is a screen lock for the app, not a second factor.** It is for a phone left on a table or lent to someone
while Logos is still signed in. It does not make signing in any harder: your password (or your fingerprint on the
login page) still signs you in, and "Use password instead" on the lock screen always works. A PIN code is short;
it only ever opens a session that is already signed in on that device.

## For people

**Settings › Sign-in › Lock Logos on this device.** It is each device's own choice: turning it on for your phone
does not lock your laptop.

| Choice | Logos locks |
| --- | --- |
| Off | never (as before) |
| Every time | each time Logos is opened or brought back to the screen on this device |
| After 5 min, 15 min, 1 hour | when Logos has not been on the screen of this device for that long |

**Unlock with** one of two things:

| | Works on | Turning the lock on |
| --- | --- | --- |
| Fingerprint or face | a device you added under Settings › Sign-in ([passkeys.md](passkeys.md)) | asks for the fingerprint once, so it is known to work |
| PIN code | any device, also when fingerprint sign-in is not set up for this Logos at all | asks for the PIN code (or has you choose one) |

- **The PIN code** is 4 to 8 digits, one per person, the same on all your devices. You type it twice to set it. One
  digit repeated, or a run such as 1234, is refused. Setting, changing or removing it needs your password typed in
  the last five minutes (you are asked for it if not).
- **A new password removes the PIN code**, and turns off any lock that only the PIN code opened: your own
  change, a password set for you by whoever manages Logos, and a reset link all do. A fingerprint lock stays.
  Set the PIN code again afterwards if you want it.
- **Locked, Logos shows one screen**, "Logos is locked":
  - a fingerprint lock asks for the fingerprint at once, with a button to try again, and **Use PIN instead** if you
    have set a PIN code;
  - a PIN lock shows a number pad. The digits are shown as dots.
  - **Use password instead** is always there. It signs that device out and opens the login page: a full sign-in.
    The lock stays on for the device and applies to the new session too.
  After unlocking you are where you were, and anything half typed is still there.
- **Five wrong PIN codes** and the PIN code is refused for that session, the right one too: use your password.
  Signing in again gives five new tries.
- **Phone notifications still arrive, with their text**, as before. The lock is about opening Logos, not about
  what the phone shows on its own lock screen (the phone's own settings decide that).
- **Not affected:** the house speaker, the agents, the calendar in other apps (CalDAV), chat in other apps, and
  your other devices.
- **Removing a device** in Settings › Sign-in (from any device) removes its fingerprint lock with it. A lost
  phone: change your password from another device, or ask whoever manages Logos to reset it; either signs every
  device out.
- **"Every time" is strict:** leaving Logos to take a photo for a chat, or to copy something from another app,
  counts as leaving. Choose a number of minutes if that is in the way.

## What the lock is, and is not

**The server keeps the lock.** It is not a screen drawn over the app. While a session is locked the server answers
every request from it with "locked" (HTTP 423), so no chat, name, list or calendar entry is fetched; the chat
connection is told to try again later. The session behind the lock is of no use for anything but unlocking until
the fingerprint or the PIN code has been checked by the server. The PIN code is checked by the server too, never in
the page, and is kept only as a slow salted hash, the same way passwords are. What was already on the page when it
locked is not drawn while locked.

It is not encryption of the phone: what the browser already keeps on the device for the chat (its keys and its copy
of recent messages) stays there, as it does when you are signed out, and the chat server's own connection for that
device is separate from the dashboard session. Someone with the skill to take a phone's browser storage apart is
stopped by the phone's own lock, not by this one. The copies Logos keeps on the device for a quick opening (Home, Notifications, the
chats' last rows, the chat's sync, where each chat opens and its noted alerts) are kept encrypted, and handed to the screens only once the server has said the
session is not locked: a locked app draws nothing from them ([opening.md](opening.md), "What is kept on the device, and against
what").

And it is not a second factor: someone who knows your password signs in and is past it.

## How the lock decides

The open page tells the server it is in use about twice a minute while it is on the screen, and when it leaves
the screen. "Every time" locks the session the moment the page says it left, and in any case after two minutes
without a word from it (an app closed without a goodbye). A number of minutes locks it once that long has passed
without a word. A locked session stays locked until the server has checked that device's own passkey (a
fingerprint lock) or your PIN code. Another person's passkey or PIN code, or your passkey from another device,
does not open it. A lock set to open with the PIN code is not opened by a fingerprint.

A session knows which device it is on because it was started with that device's passkey or turned the lock on.
After a password sign-in, the page tells the server which device this is (a note the browser keeps, or the passkey
it holds); that can only put a session under a lock, never take it out from under one.

## For developers

| | |
| --- | --- |
| Server | `gateway/auth/app_lock.py` (routes, the decision), the refusal in `gateway/auth/middleware.py`, the chat pass-through check in `gateway/matrix_proxy.py`, tables in `gateway/auth/db.py` |
| Pages | `gateway/ui/app-lock.js` (lock screen, number pad, heartbeat), `gateway/ui/signin.js` (Settings › Sign-in) |
| Tests | `tests/gateway/test_app_lock.py`, `tests/ui/checks/app_lock.mjs` (a real browser with a virtual authenticator) |

A locked session gets `423 {"error": "locked", "method", "has_pin", "pin_left"}` on every route except the ones
marked below and the bare app page (which holds nobody's data). Sessions carry a name (`sid` in the access token,
kept through refreshes in `refresh_tokens.sid`).

| Table | What |
| --- | --- |
| `lock_devices` | one row per locked device: person, time, how it opens (`finger` with its passkey, or `pin`). No row: no lock. |
| `session_locks` | which device a session is on, when its page last said it was in use, whether it is locked |
| `user_pins` | a person's PIN code, hashed (argon2, as passwords) |
| `pin_fails` | wrong PIN codes in a row, per session |

| Route | When | What |
| --- | --- | --- |
| `GET /auth/lock` | also locked | this session's lock: `{mode, method, locked, device, has_pin, pin_left}` |
| `POST /auth/lock/begin` `{passkey?}` | also locked | a challenge for the passkey this device's lock opens with (or, to turn one on, the passkey named) |
| `POST /auth/lock/finish` `{handle, credential, mode?}` | also locked | checks it and unlocks; with `mode` (unlocked only) turns the lock on with the fingerprint |
| `POST /auth/lock/pin/unlock` `{pin, mode?}` | also locked | checks the PIN code and unlocks; with `mode` (unlocked only) turns the lock on with the PIN code |
| `POST /auth/lock/seen` `{hidden?}` | also locked | the open page: in use, or it left the screen |
| `PUT /auth/lock` `{mode}` | unlocked | change the time, or `""` to turn the lock off |
| `PUT /auth/lock/pin` `{pin, password?}` | unlocked | set or change the PIN code; needs the password typed lately |
| `DELETE /auth/lock/pin` `{password?}` | unlocked | remove it, and the locks only it opened |
| `POST /auth/lock/device` `{device?, passkey?}` | unlocked | which device this is, after a password sign-in |

Audit log: `app_lock_on`, `app_lock_off`, `app_lock_pin_set`, `app_lock_pin_removed`, `app_lock_pin_locked_out`
(never the digits). They also show under People › admin actions.

None of it depends on the passkey settings: with `LOGOS_PASSKEY_*` unset the lock works with a PIN code only.
