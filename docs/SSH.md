# SSH access: run commands on your other machine

**English** · [Русский](SSH.ru.md)

Needed only if you want to start programs on another machine from the main PC, run jobs there, or
let Claude Code do it. Screens and file dragging work without SSH.

> **This is full access to the machine.** Whoever holds your private key owns it. Set up only your
> own computers, on your home network only. Never forward port 22 to the internet.

**PC** is where you control from, **machine** is what you control. Commands are for PowerShell on
Windows 11. Replace the values in `<angle brackets>`, brackets included.

## Step 1. On the PC: create a key (once for all machines)

```powershell
ssh-keygen -t ed25519 -f "$HOME\.ssh\deskswarm"
```

It asks for a passphrase. Set one if you connect by hand. For unattended use (scripts, Claude Code)
it can stay empty, then guard the file all the more.

Show the **public** half, needed in step 3:

```powershell
Get-Content "$HOME\.ssh\deskswarm.pub"
```

The file without `.pub` is the private key. Never send or copy it anywhere.

## Step 2. Find the PC's address

```powershell
ipconfig
```

Take the `IPv4` line of your cable or Wi-Fi adapter, such as `192.168.1.10`. Reserve that address in
the router, otherwise the machine stops accepting you when it changes.

## Step 3. On the machine: install and configure the SSH server

Open PowerShell **as administrator** (right-click Start → Terminal (Admin)).

Install:

```powershell
winget install --id Microsoft.OpenSSH.Preview --exact
```

Enable and start:

```powershell
Set-Service sshd -StartupType Automatic; Start-Service sshd
```

Add your key (paste the line from step 1 between the quotes):

```powershell
Set-Content "$env:ProgramData\ssh\administrators_authorized_keys" '<PUBLIC KEY>' -Encoding ascii
```

```powershell
icacls "$env:ProgramData\ssh\administrators_authorized_keys" /inheritance:r /grant '*S-1-5-32-544:F' /grant '*S-1-5-18:F'
```

This location is for an **administrator** account. For a standard account the key goes to
`C:\Users\<name>\.ssh\authorized_keys`.

Turn off password login:

```powershell
$c = "$env:ProgramData\ssh\sshd_config"; (Get-Content $c) -replace '^#?\s*PasswordAuthentication\s.*', 'PasswordAuthentication no' | Set-Content $c -Encoding ascii
```

Allow only your PC. First disable every existing rule for port 22:

```powershell
Get-NetFirewallPortFilter -Protocol TCP | Where-Object LocalPort -eq '22' | Get-NetFirewallRule | Where-Object Direction -eq 'Inbound' | Disable-NetFirewallRule
```

Then create your own:

```powershell
New-NetFirewallRule -Name DeskSwarm-SSH -DisplayName 'DeskSwarm SSH' -Direction Inbound -Protocol TCP -LocalPort 22 -RemoteAddress <PC ADDRESS> -Action Allow
```

Restart and print the user name and address of the machine:

```powershell
Restart-Service sshd; $env:USERNAME; ipconfig
```

## Step 4. On the PC: check

```powershell
ssh -i "$HOME\.ssh\deskswarm" <user>@<machine address> hostname
```

The first time it asks whether to trust the machine; answer `yes`. It must print the machine's name.

## If it does not connect

| You see | Look at |
|---|---|
| `Connection timed out` | On the machine: `Get-Service sshd` must be `Running`; the PC address in the firewall rule must be the real one |
| `Permission denied` | The key was not pasted whole or went to the wrong file; the `icacls` command was skipped |
| `Get-Service` cannot find `sshd` | The installation failed: run `winget install` again and read its output |

## Claude Code

Once step 4 works, Claude Code on the PC can run commands on the machine the same way. Tell it the
user name, address and path to the key (never paste the key itself into the chat). This gives it the
same full access you have.

## Remove the access

On the machine, as administrator:

```powershell
Stop-Service sshd; Set-Service sshd -StartupType Disabled; Remove-NetFirewallRule -Name DeskSwarm-SSH
```

To remove the server completely:

```powershell
winget uninstall --id Microsoft.OpenSSH.Preview
```
