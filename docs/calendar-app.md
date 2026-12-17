# The Calendar as its own app

The Calendar screen ([calendar.md](calendar.md)) can be installed on a phone as an app of its own, beside Logos.

The Calendar can be installed on a phone as an app of its own, beside Logos: its own name ("Logos Calendar", shown as "Calendar" under the icon), its own
icon, and it opens straight on the Calendar. It is not a second app: `/calendar` serves the one dashboard page
(`gateway/calendar_app.py` changes only the manifest link, the touch icon and where it starts), with the same
sign-in and the same service worker, so every other screen is a tap away and nothing is kept twice.

| | Logos | Calendar |
|---|---|---|
| Address | `/` | `/calendar` |
| Manifest | `/static/manifest.webmanifest` | `/static/calendar.webmanifest` |
| `id` | `/` | `/calendar` |
| `start_url` | `/?source=app` (Agents, or the person's Opens on choice) | `/calendar` (the page then shows `#/calendar`) |
| `scope` | `/` | `/calendar` |
| Icons | `icon-192.png`, `icon-512.png`, `logo.svg` | `calendar-192.png`, `calendar-512.png`, `calendar.svg` |

- **Why that scope keeps the rest of Logos in the app.** Every screen is behind the `#` of the page's address
  (`/calendar#/home`, `/calendar#/chat/…`), so moving about never leaves `/calendar` and the installed app never shows
  a browser bar. Signing in again is inside it too: an expired session at `/calendar` goes to `/calendar/login`
  (the same sign-in page), which returns to `/calendar`.
- **Two apps on one address.** They are told apart by `id`, and a page offers the app whose manifest it links, so
  `/` installs Logos and `/calendar` installs the Calendar. The Calendar's scope lies inside Logos's (web.dev advises
  separate paths where possible; Logos lives at `/`, so it cannot be avoided without moving Logos). The one effect:
  a link to `/calendar…` opened from elsewhere may open in either installed app.
- **Installing it.** On the phone, in Chrome (not inside the Logos app), open `https://<your Logos address>/calendar`.
  The Calendar screen shows "Calendar as its own app" with an Install button when Chrome offers one, and otherwise
  the way: Chrome's menu › Add to Home screen › Install. "Not now" puts the offer away on that device.
- **App drawer or only a shortcut.** Chrome on Android makes a real app (a WebAPK: in the app drawer, in Settings ›
  Apps) when the page is on HTTPS with a valid certificate and its manifest has a name, a start address, a
  standalone display and 192 and 512 px PNG icons; both manifests have all of that. Chrome has its own Google
  service build the app, and if that fails it quietly adds a plain home screen shortcut instead (a Chrome badge on
  the icon, nothing in the app drawer). A Chromium developer has said that service cannot build an app for an
  address the internet cannot reach, which a Tailscale-only address is. If "Install" gives only a shortcut on such
  an address, that is the reason, and nothing in Logos can change it; the address would have to be reachable from
  the internet (for its manifest and icons at least) at the moment of installing.
- **Notifications**: a tapped one comes forward in whichever Logos window is open, else opens Logos.

### On an address of its own (optional)

On a phone that already has Logos installed, Chrome on Android may not offer to install `/calendar` at all: the
address is inside the installed Logos app's scope (`/`), so Chrome's menu says "Open Logos" where "Install" would be.
The way round it is to give the Calendar app a host name of its own, because apps on different hosts never overlap.
Nothing is copied: the name leads to the same dashboard.

For whoever runs the machine (the names are examples):

1. **DNS:** a name beside the one Logos has, e.g. `calendar.example.org` next to `logos.example.org`, pointing at the
   same reverse proxy, with a valid certificate (the wildcard or a new one).
2. **Reverse proxy:** send that name to the same dashboard port as Logos, passing the `Host` header through
   unchanged (Caddy and Traefik do; nginx needs `proxy_set_header Host $host;`). Logos reads the host from `Host`
   alone, never from `X-Forwarded-Host`.
3. **Logos:** add `LOGOS_CALENDAR_HOST=calendar.example.org` to `~/.logos/.env` and restart the dashboard
   (`systemctl --user restart logos-gateway`). Unset, nothing changes anywhere.
4. **Phone:** in Chrome open `https://calendar.example.org`, sign in, and install it from the offer on the Calendar
   screen or Chrome's menu.

If fingerprint sign-in is on ([passkeys.md](passkeys.md)), add this address to `LOGOS_PASSKEY_ORIGINS` too, and
use the part both addresses share as `LOGOS_PASSKEY_RP_ID`; otherwise the Calendar app's sign-in page offers the
password only.

What that host serves (`gateway/calendar_app.py`):

- `/` is the Calendar app: the one dashboard page, opening on the Calendar, with
  `/static/calendar-host.webmanifest` (the same name and icons; `id`, `start_url` and `scope` are `/`). `/login` and
  `/calendar` there link the same manifest. Every other screen and every `/api` path is the same, on that host.
- **Its own sign-in.** The sign-in cookies name no domain and are `SameSite=Strict`, so the browser keeps them per
  host: one more sign-in per device, once. (Sharing one sign-in across both names would mean widening the cookies to
  the parent domain; Logos has no setting for that.)
- **Chat is not connected there until you connect it.** The chat's keys are kept by the browser per address, so in
  that app Chat asks for the chat password and recovery key like a new device would. The Calendar, Lists, Home and
  Settings need none of that. Leaving chat unconnected there is fine: use Logos itself for chat.
- **Phone alerts** are also per address and are only ever turned on by the person, so the Calendar app sends none
  unless they are turned on in it too (then both apps would alert: leave it off there).
- The main address is untouched: Logos at `/`, and `/calendar` there still works as above.
- The main app's manifest also has a **Calendar shortcut** (long-press the Logos icon).
