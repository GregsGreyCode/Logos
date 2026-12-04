# Opening a brain in Obsidian

> **Being retired (decision 4 Dec 2026).** Syncthing still runs and everything below still works, but
> the Brain screen in Logos is replacing it as the way to read and change a brain. This page stays until
> sync is switched off.

Each agent's brain is a folder of markdown on a Docker volume. `scripts/logos-sync` runs one
Syncthing container (`logos-sync`) that shares each brain as its own folder with the devices
it was given to, where Obsidian opens it as a normal vault.

A device only receives the brains it was added to. Alex's phone gets `brain-alex`, Robin's gets
`brain-robin`, and both can be given `brain-household`. The server has one device ID, so each
device pairs with it once.

## Server (once per agent)

```shell
scripts/logos-sync up robin       # share this brain; prints the server's device ID
scripts/logos-sync status         # every folder, who it is shared with, connected and pending devices
```

Syncthing 2.1.7, host networking, GUI bound to `127.0.0.1:8384`, files owned by the sandbox user.
Usage reporting and crash reporting are off. So are global discovery, relays and NAT traversal
(`scripts/logos-sync private` applies them to a Syncthing set up before 4 Dec): nothing about the
brains, not even the server's device ID or address, goes to Syncthing's public servers, and no
traffic goes through a stranger's relay. Local discovery stays on, so a device at home finds the
server by itself. To sync away from home, the device needs the tailnet (Tailscale) and the
server's tailnet address: in the device's Syncthing, edit the server device and set its addresses
to `tcp://<server's tailnet address>:22000, dynamic`.

## Each device

1. Install Syncthing (Windows: Syncthing Tray or the official installer; Android: a maintained
   Syncthing app from the Play Store or F-Droid) and Obsidian.
2. In Syncthing, add a device and enter or scan the server's device ID.
3. On the server, the device shows up as pending in `scripts/logos-sync status`. Allow it and
   share the brain: `scripts/logos-sync add robin <DEVICE-ID> "Robin's phone"`
4. On the device, accept the folder "robin brain" and choose where it lives. If no prompt
   appears (common on Android), add the folder by hand: folder ID `brain-robin` exactly, turn the
   server device on for it, and make sure it is not paused.
5. In Obsidian: "Open folder as vault" and pick that folder.

To give the same device a second brain, repeat steps 3 to 5 with the other agent's name.
Some phones stop Syncthing in the background; notes made on the phone then upload when the
Syncthing app is next opened, unless battery optimisation is turned off for it.

## What is and isn't synced

| Path | Synced | Why |
| --- | --- | --- |
| Notes (`inbox/`, `daily/`, `people/`, `projects/`, `topics/`, `files/`, `README.md`, `about-me.md`, `sharing.md`) | Yes, both ways | The brain itself (`files/` holds the notes about the vault's photos and documents) |
| `.obsidian/` settings | Yes | Same Obsidian setup on every device |
| `.obsidian/workspace*.json` | No | Per-device window state; changes constantly |
| `.git/` | No | History stays on the server; the agent commits hourly |

## Editing rules

- The person's edits win. The agent is told never to undo them and to re-read a page before editing.
- If both sides change the same file at once, Syncthing keeps both and names one
  `*.sync-conflict-*`. The agent leaves both alone and reports the page.
- Anything a device deletes or overwrites is kept on the server for 30 days in `.stversions/`,
  and the hourly git commit keeps the long-term history.
