# Welcome to my project! (Alpha)

A Command Line Interface (CLI) utility designed to automatically reject incoming Steam friend requests.

## Overview
This tool operates as a standalone executable and requires no installation. It is designed for users who wish to maintain a strict privacy policy on their Steam profiles by automating the rejection process.

**Current Version:** Alpha 1.0

## Installation & Requirements
* **Operating System:** Windows 10 / 11.
* **No Python Installation Required:** The application is compiled as a standalone `.exe` file.
* **Dependencies:** Ensure `config.txt` is always located in the same directory as the executable.

## How to Use

1.  **Download and Extract**
    Download the latest release zip file and extract the contents to a folder of your choice.

2.  **Configuration**
    Open the `config.txt` file using any text editor (Notepad, VS Code, etc.).

3.  **Enter Credentials**
    * Replace `USERNAME_HERE` with your Steam login username. The password is asked when the program starts and is never saved.

4.  **Set a Message (Optional)**
    * The message in `config.txt` is sent to everyone who invites you. `{name}` becomes the name of that person.
    * *Note: Steam does not deliver messages to non-friends, so the invite is accepted for a moment and the person is removed right after. Leave the line blank to reject invites without accepting them.*

5.  **Choose Who Is Never Rejected (Optional)**
    * Write the SteamID64 (17 digits) of these people in `config.txt`, separated with commas. `steamcommunity.com/profiles/` links work too.
    * Their invites are left for you to answer.

6.  **Block Repeated Invites (Optional)**
    * `config.txt` sets after how many invites someone is blocked. Write `0` to never block anyone.

7.  **Choose Your Status (Optional)**
    * The program does not show you as online while it is running. Write `yes` below the online question in `config.txt` if you want it to.

8.  **Launch**
    Run the `ARSI.exe` file. The terminal window will open and display the connection status.

9.  **Log In**
    Enter your Steam password on the first start, then approve the login in the Steam app or type the Steam Guard code.

After that only an encrypted login is kept in `login.dat`, and it works only for your Windows account. You are asked again when it expires. To cancel it, delete the file and remove `Auto-Refuse-Steam-Invites` from your authorized devices in the Steam Guard settings.

Every rejected invite is saved to `invites.log` with its time, the profile link and the name.

## To run in the background
1.  Run `ARSI.exe` and right click the shield icon next to the clock.
2.  Choose **Start with Windows**. The program now starts in the background when you sign in.

No window opens in this mode unless you need to log in again. The output is written to `ARSI.log` next to the executable. Use the same icon to open the logs or to stop the program. `ARSI.exe --background` starts it in this mode without a restart.

## Building from Source
1.  Install Python 3.13 and run `pip install -r requirements.txt`.
2.  Start the program with `python ARSI.py`, or build the executable with `pyinstaller --onefile --noconsole --name ARSI ARSI.py`.
3.  Run the tests with `python -m unittest discover -s tests`. They use a fake Steam server and never connect to the real one.

Every push to `main` is tested and built on GitHub. Pushing a tag such as `v1.1` also publishes the executable on the Releases page.

## Roadmap & Future Improvements

The current release (Alpha) is focused on core functionality and stability. The following features are planned for upcoming updates to enhance usability and filtering capabilities:

* **Integrated Configuration Manager:**
    Eliminate the need for manual `config.txt` editing. Future versions will include an onboard setup wizard (CLI or GUI) allowing users to securely input and store credentials directly within the application.

* **Enhanced User Interface:**
    Transition from the raw console output to a more robust interface. This includes a modernized Command Line Interface (CLI) dashboard or a lightweight Graphical User Interface (GUI) for real-time status monitoring and easier interaction.

* **Geo-Location Filtering (Region Blocking):**
    Implementation of advanced filtering logic to automatically reject friend requests based on the user's country of origin or region. This will allow for stricter control over incoming interactions.
