---
name: Device compatibility / Совместимость устройства
about: Report test results for a model and firmware / Сообщите результаты для модели и прошивки
title: "[Compatibility] "
---

### Device / Устройство

- Manufacturer and model / Производитель и модель:
- Public firmware version / Публичная версия прошивки:
- Android version and API / Версия Android и API:
- Native Termux ABI / Нативный ABI Termux:
- Termux, Termux:Boot and Tailscale versions and APK sources / Версии и источники APK:
- Wi-Fi or Ethernet / Тип подключения:

### Results / Результаты

<!-- Mark each result Pass, Fail or Not tested. Для каждого пункта укажите «Пройдено», «Ошибка» или «Не проверено». -->

| Test / Проверка | Result and steps / Результат и шаги |
| --- | --- |
| `install.sh --check` and base install / Проверка и базовая установка | |
| SSH with a key from outside the home network via Tailscale / SSH по ключу через Tailscale из внешней сети | |
| Access after cold boot without opening apps / Доступ после холодной загрузки без открытия приложений | |
| Access after standby and network interruption / Доступ после сна и сбоя сети | |
| Dashboard and metrics / Веб-панель и метрики | |
| Optional Debian, Telegram and encrypted backup / Дополнительные Debian, Telegram и шифрованная копия | |

### Reproduction or limitations / Шаги воспроизведения или ограничения

Include only sanitized output. Remove account names, device identifiers, IP and
MAC addresses, passwords, tokens, SSH keys and fingerprints, and tailnet settings.

Приложите только обезличенный вывод. Уберите имена аккаунтов, идентификаторы
устройств, IP- и MAC-адреса, пароли, токены, ключи и отпечатки SSH и настройки tailnet.
