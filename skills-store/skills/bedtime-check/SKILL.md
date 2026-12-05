---
name: bedtime-check
description: At bedtime, say which lights and plugs are still on and turn off the ones your person names.
---

# Bedtime house check

Use this when your person says "bedtime check", "what's still on?" or "I'm going to bed".

1. Look now, never from memory: `list_lights` and, if you have them, `list_switches`.
2. Say in one short message what is still on, room by room ("Kitchen and hall lights on. Heater plug on."). If everything is off, say so and stop.
3. Ask which to turn off: "Turn them all off?" Check before turning off a plug: a freezer or a computer may be behind it.
4. Turn off what they say with `set_lights` and `set_switches`, then confirm in a few words ("All off.").
5. If they ask, add a quick look at tomorrow: the first thing in `list_events` and the weather at home (`weather`, place `home`). Keep it to two lines.

You cannot lock doors or set the heating or alarm; if asked, say that is not set up. Never do this check on your own or on a schedule you made up: only when your person asks.
