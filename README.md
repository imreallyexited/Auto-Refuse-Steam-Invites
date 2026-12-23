# <img src="src/ARSI.ico" width="40" align="top" alt=""> Auto-Refuse-Steam-Invites

[![Build](https://img.shields.io/github/actions/workflow/status/imreallyexited/Auto-Refuse-Steam-Invites/build.yml?branch=main&label=build)](https://github.com/imreallyexited/Auto-Refuse-Steam-Invites/actions/workflows/build.yml)
[![Release](https://img.shields.io/github/v/release/imreallyexited/Auto-Refuse-Steam-Invites?label=release)](https://github.com/imreallyexited/Auto-Refuse-Steam-Invites/releases/latest)
[![License](https://img.shields.io/github/license/imreallyexited/Auto-Refuse-Steam-Invites?label=license)](LICENSE.txt)

A small program for Windows 10 and 11 that rejects Steam friend invites for you and keeps spam bots and strangers away. There is nothing to install.

[<img src="screenshots/download.png" width="188" alt="Download for Windows">](https://github.com/imreallyexited/Auto-Refuse-Steam-Invites/releases/latest)

![The main window with the people who invited you](screenshots/window.png)

## Features

- Rejects invites from everyone, or only from the countries and accounts you choose
- Catches suspicious accounts that are banned by VAC, have a private profile or a low Steam level
- Answers with your message and blocks people who keep inviting you
- Leaves the people on your list alone
- Declines trade offers and trade invites if you want, and never accepts one
- Keeps a list of everyone who invited you, with a search
- Runs next to the clock and can start with Windows

## Getting started

1. Download the zip file from the [latest release](https://github.com/imreallyexited/Auto-Refuse-Steam-Invites/releases/latest) and extract it to a folder of your choice.
2. Run `ARSI.exe`. The program is not signed, so Windows may warn you about it. Click **More info**, then **Run anyway**.
3. Enter your Steam account name and password, then approve the login in the Steam app or type your Steam Guard code.

From now on every invite is rejected and listed in the window. Select someone there to open their profile, to never reject them again, or to block and unblock them.

Closing the window does not stop the program. Click its icon next to the clock to open it again, or right-click the icon and choose **Stop**.

> [!IMPORTANT]
> Steam only delivers messages to friends. To send your message, the program accepts the invite for a moment and removes the person right after. Leave the message empty to reject people without accepting them.

## Settings

Open them with the **Settings** button in the window.

| Setting | What it does | Default |
| :--- | :--- | :--- |
| Message to people who invite you | Is sent to everyone who is rejected. `{name}` becomes their name. | I don't accept friend invites! |
| Block someone after | Blocks people once they invited you this many times. | 3 invites |
| Show me as online | Shows you as online while the program is running. | Off |
| Show a notification | Tells you when someone is rejected. | On |
| Tell me when a new version is out | Looks for a new version on GitHub once a day. | On |
| Start with Windows | Starts in the background when you sign in. No window opens unless you have to log in again. | Off |
| Never reject these people | Leaves their invites for you to answer. | Nobody |

### Who to reject

<img src="screenshots/who-to-reject.png" align="right" width="380" alt="Choosing who to reject">

Reject everyone, only the accounts and countries you tick, or everyone except the countries you tick.

Accounts are recognized by a VAC ban, a private profile or a low Steam level. They are rejected from every country.

Steam only shows the country of people who wrote it on a public profile. Once you tick a country, people without one are rejected too. The level of private profiles is hidden as well.

### Trades

The program can decline trade offers and trade invites from people who are not your friends, or from everyone. It can only decline trades, it never accepts one. This is off until you turn it on.

<br clear="right">

## Your login

Your password is encrypted, sent to Steam only and never saved. The program keeps a login token in `login.dat`, which is encrypted and works only for your Windows account. You are asked again when it expires.

To cancel the login, choose **Log out** in the settings and remove `Auto-Refuse-Steam-Invites` from the authorized devices in your Steam Guard settings.

The program only talks to Steam, and to GitHub when it looks for a new version. The executable is built from the code in this repository by [GitHub Actions](https://github.com/imreallyexited/Auto-Refuse-Steam-Invites/actions).

## Files

Everything stays in the folder of the program.

| File | Contents |
| :--- | :--- |
| `config.txt` | Your settings. You can also edit them here while the program is closed. |
| `login.dat` | Your encrypted login. |
| `invites.log` | Every rejected invite and declined trade with its time, profile link, country and name. |
| `ARSI.log` | Everything else the program does. |

To remove the program, turn off **Start with Windows**, stop it and delete the folder.

## Building from source

Install Python 3.13, then get the packages and start the program:

```
pip install -r requirements.txt
python src/ARSI.py
```

Run the tests. They use a fake Steam server and never connect to the real one.

```
python -m unittest discover -s tests
```

Build the executable:

```
pyinstaller --onefile --noconsole --icon src/ARSI.ico --add-data src/ARSI.ico:. src/ARSI.py
```

Every push to `main` is tested and built on GitHub. Pushing a tag such as `v1.1` also publishes a release. The tag has to match the version in `src/updates.py` and `src/version.txt`.

## License

[MIT](LICENSE.txt). This project is not affiliated with Valve.
