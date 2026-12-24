[🇧🇷 Português](README.md) · 🇺🇸 English

# Pomar Notification Center

Opens from the clock: notification history grouped by app, plus calendar, world clock, weather and reminders widgets.

Part of **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, which brings the Mac way of working to any computer running Ubuntu 24.04, especially old Macs. Development happens in `pomar-os`; this repository is a copy synced on every release, for anyone who wants to study or reuse just this program. The interface is in Brazilian Portuguese (in Pomar OS this app is called **Central de Notificações**).

![Notification Center](https://raw.githubusercontent.com/Pomar-OS/pomar-os/main/docs/imagens/central-de-notificacoes.webp)

## What it does

- History grouped by app, with relative times, Clear and Clear All; clicking a notification opens its app
- Widgets: Calendar, World Clock, Weather (open-meteo, only for the city you choose) and Reminders
- A blue dot in the menu bar when there are unread notifications
- It only observes: notifications are still handled by Plasma
- Widgets on the desktop too: right-click ▸ Edit Widgets…, Small, Medium and Large sizes, grid snapping and colors that fade when a window covers them

## Use

The easiest way is to install the whole of Pomar OS: see the [install guide](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALL.en.md).

To study or run just this program on Ubuntu 24.04 with KDE Plasma 5, the code is in `src/` (with `src/comum/`, the library shared by the apps). Dependencies for each app are listed in step `75-macos.sh` of pomar-os.

The names shown on screen come from the brand package (`src/comum/marca.py`).

## Tests

The `teste_*.py` files run headless (`QT_QPA_PLATFORM=offscreen`) with fake data and services.

## License and authors

GPL-3.0. Created by **Alan Grossi** and **Claude** (Anthropic), 2026.

