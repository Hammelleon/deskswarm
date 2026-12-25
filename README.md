# DeskSwarm

**English** · [Русский](README.ru.md)

One mouse and keyboard for all the computers in your home. Their desktops appear as windows on your
main monitor or TV, and you drag files between them as if they were extra monitors.
No cloud, no accounts, no shared folder, only your local network.

## Why

If you own more than one PC or laptop, you know the routine: walk to the other machine, move a file
with a USB stick or a messenger, keep a second keyboard on the desk. DeskSwarm removes that.
Put computers anywhere in the flat or house and work with all of them from one seat.

It also works nicely with [Claude Code](https://claude.com/claude-code): with SSH set up
([manual](docs/SSH.md)), Claude Code on the main PC can run commands on your other machines.
This is an independent project, not affiliated with or endorsed by Anthropic.

## What it does

- Finds the machines on your network and shows the chosen ones as tiles (whole monitor or half of it).
- Screen pairing is automatic: you enter the machine's key once, no PIN typing.
- **PC → machine:** drag files or folders onto its screen. They land in the Explorer folder under
  the cursor, otherwise on its desktop. Or use “Send files…”.
- **Machine → PC:** press on a file on its screen, move the mouse out of the window, release over
  your desktop or an open folder. A label with the file name follows the cursor. It is a copy.
- Frameless windows; resize by the edges when the tile is not full screen.
- Wake a sleeping machine over the wired network (Wake-on-LAN must be enabled on it).
- English and Russian interface, following the Windows language.

## How it works

| Part | Where | Job |
|---|---|---|
| Panel (Python + PySide6) | main PC | finds machines, places windows, handles drag and drop |
| Agent (Python, no packages) | every other machine | answers discovery, sends and receives files |
| [Sunshine](https://github.com/LizardByte/Sunshine) | every other machine | captures and streams its screen |
| [Moonlight](https://github.com/moonlight-stream/moonlight-qt) | main PC | shows that stream and sends mouse and keyboard |

Sunshine and Moonlight are separate programs. The installer downloads them with `winget`; this
repository does not contain or modify them.

## Install

Needs Windows 11 and `winget` on every machine. All machines in one local network marked **Private**.

Download the source (**Code → Download ZIP**) and unpack it, or build the release archive with
`python make_zip.py`.

**On every machine you want to control**

1. Run `AGENT.bat`. It installs Python if missing, Sunshine, and the agent.
2. Accept the Windows prompt: the installer gives Sunshine a new random web login so the agent can
   enter the pairing PIN. Your previous Sunshine web login is replaced.
3. When the firewall asks, allow **Private networks** only.
4. Write down the **key** printed at the end (also in `%LOCALAPPDATA%\DeskSwarm\key.txt`).

**On the main PC**

1. Install [Python 3](https://www.python.org/downloads/), then run `install.bat` and choose `1`.
   It installs Moonlight and, after asking, PySide6.
2. Start **DeskSwarm** from the desktop, press **Find**, tick a machine, press **Enter key**.
3. Press **Show screens**.

## Using it

- Choose monitor and area in the drop-down lists; they apply to open screens at once.
- **No frame** hides the title bar. To move a window by hand, switch it off for a moment.
- Close screens with **Close screens** or by closing the panel.
- Moonlight keys: `Ctrl+Alt+Shift+Q` quits a stream, `Ctrl+Alt+Shift+Z` releases the mouse.
- A second monitor for the other machine is the most comfortable setup.

## Security

- The agent accepts only commands signed with its key (HMAC-SHA256); the key is never sent.
- **File contents are not encrypted.** Use it on a network you trust. Never forward port 47555.
- From a machine the panel takes only files selected there and dragged out of the window.
- Anyone who has a machine's key can put files on it and pair a screen with it, that is, get full
  control of the machine. Treat the key like a password.

## Limits

- Windows only. Program windows do not move between machines, only files and input.
- The agent starts after someone signs in to Windows. The screen works before that, files do not.
- Selecting files with a rectangle and leaving the window also copies them.
- Away from home a VPN is needed, and discovery will not work across it.
- Early version: tested with one PC and one laptop. Several machines at once and a setup on a
  factory-clean computer have not been tested yet.

## Uninstall

On a machine: delete `DeskSwarmAgent.bat` in `shell:startup` and the folder
`%LOCALAPPDATA%\DeskSwarm`, then restart. On the main PC delete the same folder and the desktop
shortcut. Remove the engines if you do not need them: `winget uninstall LizardByte.Sunshine`,
`winget uninstall MoonlightGameStreamingProject.Moonlight`.

## Development

`python -m unittest test_deskswarm`. Code comments are in Russian.

## License

[MIT](LICENSE) for the code of this repository. Sunshine and Moonlight are GPL-3.0, PySide6 is
LGPL-3.0; each stays under its own license.
