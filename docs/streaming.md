# Answers written into the chat as they come

Without this, an agent's answer arrives as one message when the agent has finished. With it, the first words appear
as soon as the model writes them and the message grows until the answer is whole. The local model thinks first and
then writes about 13 tokens a second, so a long answer that used to appear all at once after a minute now starts
after the thinking and fills in over that minute.

Off for every agent unless switched on. A trial: see [How to try it on the dev agent](#how-to-try-it-on-the-dev-agent).

## The switch

In an agent's definition (`agents/<name>.yaml`, or `agents/<name>.local.yaml` on one machine):

```yaml
streaming: true
```

It is in use after the agent restarts (`scripts/logos-agent up <name> --no-model-load`). It must be `true` or
`false`; anything else is refused when the agent is started. Without the line, or for an agent with no Matrix chat,
the config Logos writes is exactly what it was. There is no switch on the Settings page yet.

## How the agent software does it (hermes 0.23.1)

Read in the `logos-agent:0.23.1` image (`gateway/config.py` `StreamingConfig`, `gateway/stream_consumer.py`,
`gateway/run_turn.py`, `plugins/platforms/matrix/adapter.py`), and the timing measured by running its stream consumer
against a stand-in chat with words fed at 13 a second (no agent started, no model asked).

- The switch is the top-level `streaming:` block of hermes's config: `enabled`, `transport`, `edit_interval`,
  `buffer_threshold`, `cursor`. (`display.streaming` is for hermes's terminal only.
  `display.platforms.<platform>.streaming: false` can turn it off for one platform, never on.)
- hermes **sends the first words as an ordinary message**, then **edits that message** (Matrix `m.replace`) with
  the whole answer so far, and once more when the answer is finished. Matrix has no lighter way.
- **Thinking is not sent.** The model's thinking goes down a separate path that is shown only with
  `show_reasoning` (off). Thinking written inline (`<think>…</think>`) is cut out before anything is sent. So
  nothing appears while the model thinks; the first message is the answer's first words.
- **No cursor character** in a Matrix chat: hermes drops it there whatever the config says.
- **A code block still open** is closed in what hermes sends, each time.
- **A tool call in the middle** ends the message there; what the agent writes after the tool is a **new message**.
  Without streaming, words written before a tool call ("Let me check the calendar.") are not sent at all
  (`interim_assistant_messages: false`); with streaming they are, as a message of their own.
- **A very long answer** (past about 14,900 bytes, the Matrix adapter's limit less a margin) is closed where it
  stands and goes on in a new message.
- **Scheduled messages** (briefings, the daily question) are not streamed: they arrive whole, as before.
- A reply that a Logos plugin changes after the model has finished is put right by one more edit.

## The settings Logos writes, and why

`STREAMING` in `gateway/agent_runtime.py`:

| Setting | Value | Why |
|---|---|---|
| `enabled` | `true` | the switch |
| `transport` | `edit` | the only one Matrix has |
| `edit_interval` | `1.5` | at most one edit every 1.5 s (hermes's default is 0.8 s): about 20 tokens, a line of text, per edit |
| `buffer_threshold` | `1000000` | see below |
| `cursor` | `""` | none (hermes drops it for Matrix anyway) |

Also written: `display.platforms.matrix.show_reasoning: false` (no thinking text in the chat, said outright) and
`display.platforms.api_server.streaming: false` (hermes's switch is for every platform; its HTTP API is the house
speaker's path, which stays as it was).

**`buffer_threshold` is not what its name says.** hermes edits when `edit_interval` has passed **or** when the
answer so far is at least `buffer_threshold` characters long. The second test looks at the whole answer, not at what
is new, so once an answer is longer than the threshold (24 characters by default) hermes edits on every pass of its
loop that has new text: measured, **75 edits in 6 seconds** with hermes's defaults, against **4** with the values
above. So it is set out of reach and only the interval decides.

## What the chat does with it

In Logos's own chat (`gateway/ui/chat-mx.js`):

- The answer is **one message that grows in its place**. For an edit of an agent's message only that message is
  drawn again; the rest of the page is left alone (a picture loading, words you are selecting elsewhere).
- The chat **stays at the end only if you were at the end**. Scrolled up to read, it stays where you are.
- **"… is thinking" goes with the first words.** The agent still counts as working (Stop stays, its mark pulses).
  If nothing more is written for 4 seconds while it still works (it went to look something up), the line comes back.
- **No "edited"** under an agent's message. A person's edited message still says so.
- **A table half written** is held back until its header rule has come, and a row until it is complete, so it never
  shows as lines of `|` bars. A code block still open shows as code.
- **No read receipt per edit**; one goes out when the answer is finished.
- **Counted once.** The chats list, the conversation dots and Notifications count the answer as one message
  whatever the number of edits, and show what it says now, not its first words. (Before, Notifications listed
  every edit of a message as an unread message of its own.)
- **A phone alert is never sent for an edit** (`gateway/push.py` `is_edit`), should the chat server pass one on.

The look is unchanged: an answer is laid out as a page as before (`gateway/ui/chat-page.css`).

## Costs and limits

- **Every edit is a whole new encrypted event** that carries the entire answer so far (twice: once for apps that do
  not understand edits, once for those that do, each as text and as HTML). The chat server keeps them all. A rough
  sum: an answer of N characters costs about N²/28 bytes in edits. 2,000 characters: about 27 edits, 0.15 MB.
  6,000 characters: about 80 edits, 1.3 MB. Without streaming the same answers cost 10 KB and 30 KB.
- **Encryption keys change more often** (expected from how Matrix works, not measured). A room's message key is
  replaced after 100 messages, and each replacement is sent to every device of everyone in the room. A streamed
  answer uses 20 to 80 of those, so keys change every answer or two instead of every 100 messages.
- **Each browser and phone decrypts every edit**, also the ones it missed when it next opens the chat.
- **The phone alert says only the first word or two.** The alert is made when the first message arrives, and that
  message is the first one or two tokens ("Sure", "The"). Without streaming it says the first line of the answer.
  Not fixed here.
- **More messages, and more alerts, per answer** when the agent writes something before using a tool: that text is
  now a message of its own (see above), and each new message can alert.
- **The speaker is not affected**: requests from the house speaker go through hermes's HTTP API, which is told not
  to stream, and what was said there is posted in the chat as one message as before.
- **Stopped part way** (Stop, or the agent restarted), the part already written stays in the chat.
- **Other Matrix apps** show the answer as an edited message, with their own "edited" mark.
- The agent's record of what it sent (for reactions, `logos-reactions`) is rewritten at each edit: a small file
  write every 1.5 s while an answer is written.

## How to try it on the dev agent

On the development machine, where the dev agent runs:

1. Add one line to `agents/dev.local.yaml`:

   ```yaml
   streaming: true
   ```

2. Restart the dev agent:

   ```
   scripts/logos-agent up dev --no-model-load
   ```

3. Check what was written:

   ```
   scripts/logos-agent exec dev -- grep -A 5 '^streaming:' /opt/data/config.yaml
   ```

   It should show `enabled: true`, `edit_interval: 1.5` and `buffer_threshold: 1000000`.

4. In the Logos chat with the dev agent, ask in turn:
   - something with a short answer ("What is the capital of France?");
   - something with a long answer that has a table and a code block ("Compare three ways to cook rice in a table,
     then give me a shopping list in a code block");
   - something that needs a tool ("What is on my calendar tomorrow?");
   - a long answer, and press Stop half way;
   - a long answer with the phone locked and Logos closed on it;
   - a long answer, and scroll up while it is written;
   - the same in a group with the dev agent, naming it.

5. Look at:
   - the words appear a line at a time, about every 1.5 s, in one message, with no flicker elsewhere on the page;
   - "is thinking" shows while the model thinks and goes with the first words;
   - no "edited" under the answer; the table and the code block read well while they are written;
   - the phone: **one** alert per answer, not one per edit, and what it says (expected: the first word only);
   - with a tool: how many messages the answer became, and whether the words before the tool are wanted;
   - the chats list and Notifications: one unread, saying the answer as it ended;
   - the agent's log for edits refused or slowed by the chat server
     (`scripts/logos-agent exec dev -- grep -i 'stream\|flood\|edit' /opt/data/logs/gateway.log | tail`);
   - the chat server's disk use before and after a day of it.

6. To switch it off: remove the line and run step 2 again.
