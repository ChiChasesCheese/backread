# Connect Slack

backread answers when someone mentions it. The draft comes to you in a private message, and nothing is posted until you press Send. The reply appears as the app, not as you.

It connects outwards, so your computer needs no public address.

1. Open <https://api.slack.com/apps>, choose **Create New App**, then **From a manifest**. Pick your workspace and paste:

   ```yaml
   display_information:
     name: backread
   features:
     app_home:
       messages_tab_enabled: true            # this is where your drafts arrive
       messages_tab_read_only_enabled: true  # it answers mentions, not what you type to it there
     bot_user:
       display_name: backread
   oauth_config:
     scopes:
       bot:
         - app_mentions:read   # to hear a mention
         - chat:write          # to send you drafts, and the reply you approve
         - im:write            # to open the private message to you
         - channels:history    # to read the thread it is mentioned in, and to see whether a reply went out
         - groups:history
   settings:
     event_subscriptions:
       bot_events:
         - app_mention
     interactivity:
       is_enabled: true
     socket_mode_enabled: true
   ```

2. **Install to Workspace**, and copy the **Bot User OAuth Token** (`xoxb-`).
3. Under **Basic Information**, create an **App-Level Token** with the scope `connections:write` (`xapp-`).
4. In Slack, open your own profile, then **Copy member ID**.
5. Invite the app to a channel. Then, in the folder of this repository:

   ```sh
   uv tool install ".[slack]"
   backread service install --owner U0123ABCD
   ```

   First it tries what it will need: the repository, the folder of your sessions, and one short question to Claude. Then it asks for the two tokens, checks them with Slack, sends you a first message there, and starts. If you do not get that message, `--owner` is somebody else, who would see your drafts: remove it and use your own member ID. From then on it runs in the background: it starts again after a crash and when you log in. Add `--default-repo ~/code/shop` to say where to look when no past session covers a question, or when the session does not show which repository it was about. Without it, backread tells you that it does not know which repository is meant.

   Anyone in the channel can mention it, and every question is paid for by your Claude plan. So it looks into 20 questions in 24 hours and leaves the rest alone; it tells you when that happens. `--per-day` changes the number. Questions you ask in a terminal do not count.

   On a Mac, do this in Terminal on the Mac itself. Over SSH the keychain is often locked.

| To | Run |
|---|---|
| see whether it runs, and what it said last | `backread service status` |
| see which drafts and questions still wait for you | `backread waiting`; pick one, and it comes up in Slack again |
| stop it and delete its tokens | `backread service remove` |
| remove the program as well | `uv tool uninstall backread` |
| delete what it remembers | `rm -r ~/.backread` |
| use a newer version | `uv tool install --force ".[slack]"`, then `backread service install` again; it does not ask for the tokens twice |

To try it in a terminal first, set `SLACK_BOT_TOKEN` and `SLACK_APP_TOKEN` and run `backread slack --owner U0123ABCD`. Ctrl-C stops it.

## What it reads

When it is mentioned in a thread, it reads that thread up to the mention, and nothing else in the channel. A bare "@backread" is enough. Claude turns the thread into one question; you see that question above every draft, next to what was really written, who asked, and a link back to the thread. People become "person 1" and "person 2", known kinds of secrets are masked, and pictures and files are not opened. The thread itself is not stored.

When it finds no past session, you get a message of its own with the two that are closest by their words, each with a **Use this** button. A press closes the draft that was made without it and looks again; if that look fails, the draft is back. After you have pressed Send, it is too late to switch.

After you press a button, the card says what became of it, and its buttons go: on its way, in the thread, refused, dropped, or replaced by a newer version. The change can come a moment later than the thing itself; a reply never waits for it. If the line breaks just when a card is shown, you may get it twice, and then the first one keeps its buttons. Pressing them is harmless: you hear what became of the draft. `backread waiting` always tells you what is really open.

## Where the tokens are

On a Mac, in your login keychain. On Linux, in `~/.backread/slack-tokens.json`, which only you can read. That keeps other accounts out. It does not keep out programs that you run yourself, on either system.

Use a workspace of your own, or ask whoever runs your company's workspace first. Your past sessions may hold things that a channel should not see, and the app can only show you the draft: you are the check.

## What can go wrong

- `backread service status` says whether it is connected, not only whether it runs, and shows the last lines of its log. While it runs, the same trouble gets one line an hour. A log of more than a megabyte is cut to its last part. The exit code is 0 only when it runs and is connected.
- While your computer sleeps, nothing is answered. Slack tries a mention again for about six minutes and then drops it. Turning on **Delayed Events** under Event Subscriptions makes it try hourly for a day; Slack's pages do not say whether that also covers the way backread connects, and it has not been tried.
- If the line breaks right after Slack takes a message, backread looks for it before sending again. If Slack is slow to show it, the reply could appear twice. If the thread cannot be read for a whole day, you are told to look for yourself, and it is not sent again.
- Slack may refuse a card. Then you get the same words without buttons, and why. Everything else goes on.
- A draft waits as long as it has to. When you press Send, its evidence is looked up again, and if the code has changed underneath it, nothing is sent. You get a **Look again** button for that.
- When Claude Code is over its limit, signed out or offline, you hear that, with the same button. Nothing is tried again by itself, because that would spend your plan while nobody looks.
