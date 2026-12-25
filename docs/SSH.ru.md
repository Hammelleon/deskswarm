# Доступ по SSH: управлять второй машиной командами

[English](SSH.md) · **Русский**

Нужен, если хочешь с основного ПК запускать программы на другой машине, гонять задачи
или дать это делать Claude Code. Для самих экранов и перетаскивания файлов SSH не нужен.

> **Это полный доступ к машине.** У кого есть твой приватный ключ, тот на ней хозяин.
> Настраивай только свои компьютеры и только в домашней сети. Порт 22 в интернет не пробрасывай.

Обозначения: **ПК** — откуда управляешь. **Машина** — та, которой управляешь.
Команды для PowerShell в Windows 11. Замени значения в `<угловых скобках>`, сами скобки убери.

## Шаг 1. На ПК: создать ключ (один раз на все машины)

```powershell
ssh-keygen -t ed25519 -f "$HOME\.ssh\deskswarm"
```

На вопрос о пароле ключа: задай его, если будешь подключаться сам. Для автоматической работы
(скрипты, Claude Code) можно оставить пустым — тогда особенно береги файл.

Показать **публичную** часть ключа, она понадобится на шаге 3:

```powershell
Get-Content "$HOME\.ssh\deskswarm.pub"
```

Файл без `.pub` — приватный. Его никому не отправляют и никуда не копируют.

## Шаг 2. Узнать адрес ПК

```powershell
ipconfig
```

Строка `IPv4` у кабеля или Wi-Fi, например `192.168.1.10`. Лучше закрепить этот адрес за ПК
в настройках роутера, иначе после смены адреса машина перестанет тебя пускать.

## Шаг 3. На машине: поставить и настроить SSH-сервер

Открой PowerShell **от имени администратора** (правой по «Пуск» → «Терминал (администратор)»).

Установить:

```powershell
winget install --id Microsoft.OpenSSH.Preview --exact
```

Включить и запустить:

```powershell
Set-Service sshd -StartupType Automatic; Start-Service sshd
```

Добавить свой ключ (вставь строку из шага 1 между кавычками):

```powershell
Set-Content "$env:ProgramData\ssh\administrators_authorized_keys" '<ПУБЛИЧНЫЙ КЛЮЧ>' -Encoding ascii
```

```powershell
icacls "$env:ProgramData\ssh\administrators_authorized_keys" /inheritance:r /grant '*S-1-5-32-544:F' /grant '*S-1-5-18:F'
```

Это путь для учётной записи **администратора**. Для обычной учётной записи ключ кладётся
в `C:\Users\<имя>\.ssh\authorized_keys`.

Запретить вход по паролю:

```powershell
$c = "$env:ProgramData\ssh\sshd_config"; (Get-Content $c) -replace '^#?\s*PasswordAuthentication\s.*', 'PasswordAuthentication no' | Set-Content $c -Encoding ascii
```

Пускать только с твоего ПК. Сначала выключить все прежние правила на порт 22:

```powershell
Get-NetFirewallPortFilter -Protocol TCP | Where-Object LocalPort -eq '22' | Get-NetFirewallRule | Where-Object Direction -eq 'Inbound' | Disable-NetFirewallRule
```

Затем создать одно своё:

```powershell
New-NetFirewallRule -Name DeskSwarm-SSH -DisplayName 'DeskSwarm SSH' -Direction Inbound -Protocol TCP -LocalPort 22 -RemoteAddress <АДРЕС ПК> -Action Allow
```

Перезапустить и узнать имя пользователя и адрес машины:

```powershell
Restart-Service sshd; $env:USERNAME; ipconfig
```

## Шаг 4. На ПК: проверить

```powershell
ssh -i "$HOME\.ssh\deskswarm" <имя>@<адрес машины> hostname
```

В первый раз спросит, доверять ли машине, — ответь `yes`. Должно напечатать имя машины.

## Если не подключается

| Что видно | Где искать |
|---|---|
| `Connection timed out` | На машине: `Get-Service sshd` (должен быть `Running`); адрес ПК в правиле брандмауэра совпадает с настоящим |
| `Permission denied` | Ключ вставлен не целиком или не в тот файл; не выполнена команда `icacls` |
| `Get-Service` не находит `sshd` | Установка не прошла — повтори `winget install` и прочитай, что он написал |

## Claude Code

Когда команда из шага 4 работает, Claude Code на ПК может выполнять команды на машине тем же
способом. Скажи ему имя пользователя, адрес и путь к ключу (сам ключ в чат не вставляй).
Это даёт ему тот же полный доступ, что и тебе.

## Убрать доступ

На машине, от администратора:

```powershell
Stop-Service sshd; Set-Service sshd -StartupType Disabled; Remove-NetFirewallRule -Name DeskSwarm-SSH
```

Удалить программу совсем:

```powershell
winget uninstall --id Microsoft.OpenSSH.Preview
```
