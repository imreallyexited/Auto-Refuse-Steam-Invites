# Welcome to my project!

A small Windows utility designed to automatically reject incoming Steam friend requests.

![The main window with the people who invited you](screenshots/window.png)

## Overview
This tool operates as a standalone executable and requires no installation. It is designed for users who wish to maintain a strict privacy policy on their Steam profiles by automating the rejection process.

**Current Version:** 1.1

## Installation & Requirements
* **Operating System:** Windows 10 / 11.
* **No Python Installation Required:** The application is compiled as a standalone `.exe` file.
* **Files:** The program keeps its settings, login and logs next to the executable.

## How to Use

1.  **Download and Extract**
    Download the latest release zip file and extract the contents to a folder of your choice.

2.  **Launch**
    Run the `ARSI.exe` file. Its window shows the connection status and everyone who invited you.

3.  **Log In**
    Enter your Steam account name and password on the first start, then approve the login in the Steam app or type the Steam Guard code.

4.  **Change the Settings (Optional)**
    Click **Settings** in the window.
    * The message is sent to everyone who is rejected. `{name}` becomes the name of that person.
    * *Note: Steam does not deliver messages to non-friends, so the invite is accepted for a moment and the person is removed right after. Leave the message empty to reject invites without accepting them.*
    * You can choose after how many invites someone is blocked.
    * The program does not show you as online while it is running, unless you want it to.
    * You get a notification when someone is rejected, unless you turn it off.
    * The program looks for a new version on GitHub once a day and tells you about it, unless you turn it off.
    * Invites from the people in the list are never rejected and left for you to answer.
    * In the **Who to reject** tab you can reject only some countries or regions, or everyone except them.
    * Suspicious accounts can be rejected from every country: the ones that are banned by VAC, have a private profile or a low level.
    * *Note: Steam only shows the country of people who wrote it on a public profile. Once you choose a country, invites from people without one are rejected. The level of private profiles is hidden too.*
    * In the **Trades** tab you can decline trade offers and trade invites from people who are not your friends or from everyone. The program can only decline trades, it never accepts one.

    ![Choosing who to reject](screenshots/who-to-reject.png)

5.  **Manage People (Optional)**
    Select someone in the window to open their profile, to never reject them again or to block and unblock them. You can also search the list and delete old entries.

Closing the window does not stop the program. Click its icon next to the clock to open the window again, or right click it and choose **Stop**.

The password is never saved. Only an encrypted login is kept in `login.dat`, and it works only for your Windows account. You are asked again when it expires. To cancel it, choose **Log out** in the settings and remove `Auto-Refuse-Steam-Invites` from your authorized devices in the Steam Guard settings.

The settings are saved to `config.txt`. You can also edit this file yourself while the program is closed.

Every rejected invite and declined trade is saved to `invites.log` with its time, the profile link, the country and the name. Everything else the program does is written to `ARSI.log`.

## To run in the background
Tick **Start with Windows** in the settings. The program now starts in the background when you sign in.

No window opens in this mode unless you need to log in again. Click the icon next to the clock when you want to see it. `ARSI.exe --background` starts the program in this mode without a restart.

## Building from Source
1.  Install Python 3.13 and run `pip install -r requirements.txt`.
2.  Start the program with `python ARSI.py`, or build the executable with `pyinstaller --onefile --noconsole --name ARSI --icon ARSI.ico --add-data ARSI.ico:. --version-file version.txt ARSI.py`.
3.  Run the tests with `python -m unittest discover -s tests`. They use a fake Steam server and never connect to the real one.

Every push to `main` is tested and built on GitHub. Pushing a tag such as `v1.1` also publishes the executable on the Releases page. The version in `updates.py`, `version.txt` and this file has to be the same.
