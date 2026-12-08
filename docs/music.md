# Music at the speaker, from your own Spotify (8 Dec 2026)

"Play some jazz" at the house speaker starts it on a Spotify Connect speaker (an Echo, a hi-fi, a TV) from the
Spotify account of whoever asked. Logos does it itself, without the model. The speaker that plays need not hear
anything: an Echo's microphone can stay off, because Logos asks Spotify, and Spotify tells the Echo.

Code: `gateway/spotify.py` (Spotify), `gateway/speaker_music.py` (the words, whose account), `gateway/spotify_api.py`
and Settings › Spotify (connecting), the hook in `gateway/voice_converse.py`. Tests: `tests/unit/test_speaker_music.py`,
`tests/gateway/test_spotify_api.py`, `tests/ui/checks/spotify.mjs`. Spotify is always a stand-in in the tests; see
"Not tried for real yet" below.

## Set up

1. **Once, whoever manages Logos.** Spotify wants every caller registered. At
   [developer.spotify.com](https://developer.spotify.com/dashboard) create an app, tick **Web API**, and add the
   Redirect URI Settings › Spotify shows (`https://<your Logos>/api/v2/spotify/callback`; Spotify accepts only
   https). Paste the app's **Client ID** into Settings › Spotify. There is no secret to keep: sign-in uses PKCE.
   While the app is in Spotify's "development mode", add each person's Spotify email under the app's **User
   Management**, or their sign-in is refused.
2. **Each person, once.** Settings › Spotify › Connect Spotify, sign in at Spotify, allow Logos. Premium is needed:
   Spotify refuses to start playback for a free account.
3. **The speaker, once per household.** Start any song on the Echo from the Spotify app (Spotify lists a speaker
   only while it is awake), then choose it under **Music plays on**. An Echo appears in Spotify once Spotify is
   linked in the Alexa app (Settings › Music & Podcasts).

## What you can say

| Say | What happens |
| --- | --- |
| "play some jazz", "mets du jazz" | a playlist of it (your own playlist of that name first) |
| "play Kind of Blue by Miles Davis" | that song, else that album |
| "play Miles Davis", "play something by Nina Simone" | the artist |
| "play the album Discovery", "joue l'album Discovery de Daft Punk" | the album |
| "play the song Yesterday by the Beatles" | the song |
| "play my playlist Sunday", "play my road trip playlist" | your own playlist, by name |
| "play my liked songs", "joue mes titres likés" | your liked songs (the last 50) |
| "play some music", "play Spotify" | goes on with what you had, else your liked songs |
| "… on Béré's Spotify", "… sur le Spotify de Greg" | from that person's account |
| "pause", "stop", "resume", "next", "previous" | the music (when the speaker that heard it plays nothing itself) |
| "turn the music up", "music volume 40", "baisse la musique" | the music's volume ("volume up" alone is still the speaker that heard you) |
| "what's playing", "c'est quoi cette chanson" | "That's So What by Miles Davis." |

Only the whole request, as with the other quick commands. "Play the news", "play BBC Radio 4", "play a game",
"play jazz in the kitchen", "put on the heating" are not music from Spotify and go to the agent as before. After
"put on", "mets", "lance", "passe" the words must say it is music ("some …", "du …", "the album …", "… on
Spotify"): "put on the lamp" stays a quick command for the lights, which are tried first.

## On Home: the Music widget

Home › **Edit** › **Add** › **Music** (8 Dec; `gateway/spotify_api.py` `music_now`, kind `music` in
`gateway/widgets.py`). It says what a Spotify account of your household plays now, the artist, where ("on Echo
Studio") and, when more than one account is connected, whose Spotify it is, with previous, play or pause and next:
the same music, and the same people, as "pause" and "next" at the speaker. Compact is one line with play or pause.
Anyone of the household may use it, connected or not. With nothing playing it says so; music started from a Spotify
account that is not connected here cannot be seen (Spotify only tells an account about its own music). Not set up, or
nobody connected: a line and a link to Settings › Spotify. It is not put on anyone's Home by itself. Home asks every
15 s; Logos asks Spotify at most every 8 s for the whole household, and at once after a button.

## Whose Spotify

1. **The one named**: "… on Béré's Spotify". Someone of this household who has connected; the name as the speech
   to text spelt it is matched by how close it is.
2. **Else the one who spoke**, told from their voice (the voice print, [voice.md](voice.md)).
3. **Else**, the voice not recognised: the only account connected in the household; with several, Logos asks
   **"Whose Spotify: Greg's or Béré's?"** and listens for the answer ("never mind" drops it).

Someone recognised whose own account is not connected is told so ("Your Spotify isn't connected, Sam"); nobody
else's is used unasked. With more than one account connected in the household the answer always says whose it is:
"Playing Kind of Blue by Miles Davis, on Greg's Spotify." Pause, next, stop and the volume need no name: they go to
whichever connected account is playing.

Anyone in the household may name another's account. A personal agent still answers only its own people; the
household agent answers anyone, so a guest can ask for music and is asked whose.

## What is kept, and where

- `~/.config/logos/spotify/app.json`: the app's Client ID.
- `~/.config/logos/spotify/<username>.json` (0600): that person's login (Spotify's refresh token), the account's
  name and whether it is Premium. Never sent to a browser, an agent or a log. Deleted when they disconnect, and when
  the person is removed. Not part of an agent's export ([agent-export.md](agent-export.md)): they connect again.
- `~/.config/logos/spotify/players.json`: each household's chosen speaker, by name and id.

Logos asks Spotify only for: who the account is, its speakers, a search, its playlists and liked songs, play,
pause, next, previous, the volume and what is playing. Never logged: what was asked for or played, only the kind.

## When it does not work

- **"Spotify can't see the Echo Studio right now."** An idle Echo drops off Spotify's list. Logos still tries it by
  the id it kept; when that does not wake it, start any song on it from the Spotify app once.
- **"… needs connecting again."** The login ended (Logos was removed at Spotify, or it is long unused): Settings ›
  Spotify › Connect again.
- **"Spotify only lets Premium accounts be played this way."**

## Not tried for real yet, and not done

- Built and tested against a stand-in for Spotify (8 Dec). The first real sign-in, search and play on an Echo are
  still to do; Spotify's limits for apps in development mode (how many people, which playlists a search returns) are
  as its dashboard says on the day.
- No area in Settings › Permissions yet: any agent that answers at the speaker can be asked for music.
- In chat ("play some jazz" typed to an agent) it is not a quick command.
- One music speaker per household, not one per room; podcasts, radio and queueing ("play this next") are not there.
