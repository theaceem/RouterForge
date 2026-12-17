"""Tiny message catalog (ru/en). Usage: t("key", name=value)."""
from __future__ import annotations

_lang = "en"

M = {
 "pause.forkop_only": {"en": 'Section pauses are available for Forkop only.', "ru": 'Пауза секций доступна только для Forkop.'},
 "pause.failed": {"en": 'Router could not change the section pause.', "ru": 'Не удалось изменить паузу секции на роутере.'},
 "pause.rollback_failed": {"en": 'Forkop did not recover. Check its status and restore the snapshot if needed.', "ru": 'Forkop не восстановился. Проверьте его состояние и при необходимости восстановите снимок.'},
 "pause.apply_failed": {"en": 'Forkop rejected the change. The previous section state was restored.', "ru": 'Forkop не принял изменение. Прежнее состояние секции восстановлено.'},
 "pause.no_section": {"en": 'This section no longer exists.', "ru": 'Этой секции больше нет.'},
 "pause.busy": {"en": 'Another section change is running. Try again shortly.', "ru": 'Другая секция сейчас меняется. Попробуйте чуть позже.'},
 "pause.pending": {"en": 'Apply or discard unsaved Forkop changes in LuCI first.', "ru": 'Сначала примените или отмените несохранённые изменения Forkop в LuCI.'},
 "pause.disabled": {"en": 'This section is already disabled.', "ru": 'Эта секция уже выключена.'},
 "pause.clock": {"en": 'Synchronize the router clock before setting a timer.', "ru": 'Перед установкой таймера синхронизируйте часы роутера.'},
 "sub.no_remote": {"en": "Forkop did not expose any remote subscriptions in its running configuration.", "ru": "В запущенной конфигурации Forkop нет доступных для обновления удалённых подписок."},
 "pause.dependent": {"en": 'A Forkop setting uses this section for DNS or downloads. Change that setting before pausing.', "ru": 'Forkop использует эту секцию для DNS или загрузок. Перед паузой измените эту настройку.'},
 # stages
 "st.connect": {"en": "Connecting to the router", "ru": "Подключение к роутеру"},
 "st.detect": {"en": "Detecting the model", "ru": "Определение модели"},
 "st.firmware": {"en": "Flashing OpenWrt", "ru": "Прошивка OpenWrt"},
 "st.snap_before": {"en": "Snapshot - before", "ru": "Снимок - до"},
 "st.lan": {"en": "LAN subnet", "ru": "Подсеть LAN"},
 "st.time": {"en": "Time and timezone", "ru": "Время и часовой пояс"},
 "st.net": {"en": "Router internet access", "ru": "Интернет на роутере"},
 "st.install": {"en": "Installing the VPN backend", "ru": "Установка VPN-компонента"},
 "st.vpn": {"en": "VPN configuration", "ru": "Настройка VPN"},
 "st.wifi": {"en": "Wi-Fi", "ru": "Wi-Fi"},
 "st.system": {"en": "Router password", "ru": "Пароль роутера"},
 "st.apply": {"en": "Applying", "ru": "Применение"},
 "st.verify": {"en": "Verification", "ru": "Проверка"},
 "st.snap_after": {"en": "Snapshot - after", "ru": "Снимок - после"},
 "st.report": {"en": "Report", "ru": "Отчёт"},
 # generic
 "done": {"en": "done", "ru": "готово"},
 "skipped": {"en": "skipped", "ru": "пропущено"},
 "cancelled": {"en": "Stopped by the user.", "ru": "Остановлено пользователем."},
 # connect / detect
 "err.no_ssh": {"en": "The router does not answer over SSH", "ru": "Роутер не отвечает по SSH"},
 "hint.no_ssh": {"en": "Check the cable (LAN port), power, and that the PC got an address in the router's subnet.",
                 "ru": "Проверьте кабель (LAN-порт), питание и что ПК получил адрес в подсети роутера."},
 "err.auth": {"en": "Router {host} found, but the password was rejected", "ru": "Роутер {host} найден, но пароль не подошёл"},
 "hint.auth": {"en": "Enter the current root password (a fresh OpenWrt has none).",
               "ru": "Введите текущий root-пароль (у свежего OpenWrt его нет)."},
 "err.stock": {"en": "The router runs stock firmware, OpenWrt is not installed yet",
               "ru": "На роутере заводская прошивка, OpenWrt ещё не установлена"},
 "err.no_board": {"en": "The router did not report its model", "ru": "Роутер не сообщил модель"},
 "err.refused_profile": {"en": "This variant is not supported: {board}", "ru": "Эта модификация не поддерживается: {board}"},
 "err.model_mismatch": {"en": "Selected '{chosen}', but '{found}' is connected", "ru": "Выбрано «{chosen}», а подключён «{found}»"},
 "hint.model_mismatch": {"en": "Pick the right model or use auto-detect. Nothing was changed.",
                         "ru": "Выберите правильную модель или автоопределение. Ничего не изменено."},
 "err.old_openwrt": {"en": "OpenWrt {rel} is too old (need 24.10 or newer)", "ru": "OpenWrt {rel} слишком старая (нужна 24.10 или новее)"},
 "err.no_pkgmgr": {"en": "No package manager (apk/opkg) on the router", "ru": "На роутере нет менеджера пакетов (apk/opkg)"},
 "err.low_ram": {"en": "Not enough RAM: {have} MB, need at least {need} MB", "ru": "Мало оперативной памяти: {have} МБ, нужно минимум {need} МБ"},
 "err.low_flash": {"en": "Not enough free flash: {have} MB, need at least {need} MB", "ru": "Мало места во flash: {have} МБ, нужно минимум {need} МБ"},
 "warn.ram": {"en": "RAM {have} MB is below the recommended {rec} MB", "ru": "ОЗУ {have} МБ меньше рекомендуемых {rec} МБ"},
 "warn.flash": {"en": "Free flash {have} MB is below the recommended {rec} MB", "ru": "Свободно {have} МБ flash, рекомендуется {rec} МБ"},
 "warn.generic_profile": {"en": "Model {board} is not in the verified list - generic mode, capability checks passed",
                          "ru": "Модели {board} нет в списке проверенных - универсальный режим, проверки возможностей пройдены"},
 # firmware
 "fw.cached": {"en": "image from cache: {name}", "ru": "образ из кэша: {name}"},
 "fw.verified": {"en": "image downloaded and verified (SHA-256): {name}", "ru": "образ скачан и сверен по SHA-256: {name}"},
 "fw.bad_hash": {"en": "Image checksum mismatch - file deleted, router untouched", "ru": "Контрольная сумма образа не совпала - файл удалён, роутер не тронут"},
 "fw.no_image": {"en": "No suitable image for {board} in OpenWrt {ver}", "ru": "Нет подходящего образа для {board} в OpenWrt {ver}"},
 "fw.rejected": {"en": "The router rejected the image (sysupgrade -T) - not flashing", "ru": "Роутер отклонил образ (sysupgrade -T) - прошивку не запускаю"},
 "fw.upload_mismatch": {"en": "Image on the router differs from the source (transfer error) - not flashing", "ru": "Образ на роутере не совпал с исходным (сбой передачи) - прошивку не запускаю"},
 "fw.no_return": {"en": "The router did not come back after flashing in time", "ru": "Роутер не вернулся после прошивки за отведённое время"},
 "fw.flashed": {"en": "OpenWrt {rel} installed", "ru": "OpenWrt {rel} установлена"},
 "fw.already": {"en": "permanent OpenWrt already installed - skipped", "ru": "постоянная OpenWrt уже стоит - пропуск"},
 # network / time / lan
 "lan.already": {"en": "already {ip}", "ru": "уже {ip}"},
 "lan.moved": {"en": "moved to {ip}", "ru": "переехали на {ip}"},
 "lan.lost": {"en": "Subnet changed, but the PC cannot see the router at {ip}", "ru": "Подсеть сменена, но ПК не видит роутер на {ip}"},
 "hint.lan_lost": {"en": "Re-plug the cable (or renew the DHCP lease) and run again - finished steps are safe to repeat.",
                   "ru": "Выдерните и вставьте кабель (или обновите DHCP) и запустите снова - сделанное повторно не ломается."},
 "time.ok": {"en": "{tz}, clock synced ({drift} s)", "ru": "{tz}, часы сверены ({drift} с)"},
 "time.drift": {"en": "Router clock differs from the PC by {drift} s - TLS will fail", "ru": "Часы роутера отличаются от ПК на {drift} с - TLS работать не будет"},
 "net.ok": {"en": "DNS ok, WAN {wan}", "ru": "DNS ✓, WAN {wan}"},
 "net.none": {"en": "The router has no internet (github.com does not resolve)", "ru": "У роутера нет интернета (github.com не резолвится)"},
 "hint.net": {"en": "Plug your home router / ISP cable into the WAN port and check it has internet.",
              "ru": "Подключите домашний роутер / кабель провайдера в WAN-порт и проверьте, что там есть интернет."},
 # install / vpn
 "inst.already": {"en": "already installed: {ver}", "ru": "уже установлен: {ver}"},
 "inst.fetch_fail": {"en": "Could not download the installer from GitHub", "ru": "Не скачался установщик с GitHub"},
 "inst.failed": {"en": "{name} was not installed", "ru": "{name} не установился"},
 "vpn.done": {"en": "{n} exclusions, whole LAN {net} through the VPN", "ru": "{n} исключений, весь LAN {net} через VPN"},
 "vpn.write_fail": {"en": "VPN settings were not written", "ru": "Настройки VPN не записались"},
 "vpn.draft": {"en": "The Forkop template is a DRAFT (not verified on real hardware) - the final check decides",
               "ru": "Шаблон Forkop - ЧЕРНОВИК (не проверен на железе) - решает итоговая проверка"},
 "wifi.done": {"en": "'{ssid}' on {n} radios, WPA2, country {cc}", "ru": "«{ssid}» на {n} радио, WPA2, страна {cc}"},
 "wifi.no_radio": {"en": "No Wi-Fi radio found on the router", "ru": "На роутере не найдено Wi-Fi радио"},
 "wifi.write_fail": {"en": "Wi-Fi settings were not written", "ru": "Настройки Wi-Fi не записались"},
 "sys.skipped": {"en": "skipped", "ru": "пропущено"},
 "sys.fail": {"en": "Could not change the root password", "ru": "Не удалось сменить root-пароль"},
 "sys.ok": {"en": "new root password saved in the secrets file", "ru": "новый root-пароль сохранён в файле секретов"},
 "apply.fail": {"en": "The VPN service did not start after configuration", "ru": "VPN-сервис не запустился после настройки"},
 "hint.apply": {"en": "Check the link/subscription. The previous configuration is restored automatically.",
                "ru": "Проверьте ссылку/подписку. Прежняя конфигурация восстанавливается автоматически."},
 "apply.ok": {"en": "VPN service running, Wi-Fi reloaded", "ru": "VPN-сервис запущен, Wi-Fi перечитан"},
 "rollback.done": {"en": "configuration rolled back to the snapshot", "ru": "конфигурация возвращена из снимка"},
 "rollback.failed": {"en": "automatic rollback failed - restore manually from the snapshot", "ru": "автооткат не удался - восстановите вручную из снимка"},
 # verify
 "chk.service": {"en": "VPN service running", "ru": "VPN-сервис запущен"},
 "chk.autostart": {"en": "VPN service autostart", "ru": "VPN-сервис в автозапуске"},
 "chk.config": {"en": "VPN settings written exactly", "ru": "Настройки VPN записаны точно"},
 "chk.ssid": {"en": "SSID written exactly", "ru": "SSID записан точно"},
 "chk.wifikey": {"en": "Wi-Fi password written exactly", "ru": "Пароль Wi-Fi записан точно"},
 "chk.country": {"en": "Wi-Fi country {cc}", "ru": "Страна Wi-Fi {cc}"},
 "chk.radios": {"en": "Wi-Fi radios up", "ru": "Wi-Fi радио подняты"},
 "chk.tz": {"en": "Timezone {tz}", "ru": "Часовой пояс {tz}"},
 "chk.lan": {"en": "LAN {ip}", "ru": "LAN {ip}"},
 "chk.exit_server": {"en": "PC exits via the VPN server ({ip})", "ru": "ПК выходит через VPN-сервер ({ip})"},
 "chk.exit_changed": {"en": "PC external IP changed ({old} -> {new})", "ru": "Внешний IP ПК изменился ({old} -> {new})"},
 "chk.exit_none": {"en": "PC exit IP not confirmed (no answer from the IP service)", "ru": "Выход ПК не подтверждён (нет ответа сервиса IP)"},
 "verify.bad": {"en": "Check failed: {items}", "ru": "Проверка не прошла: {items}"},
 "hint.verify": {"en": "A snapshot from before the change exists - you can roll back.", "ru": "Снимок «до» сохранён - можно откатить."},
 "verify.soft": {"en": "main checks ok; not confirmed: {items}", "ru": "основное ✓; не подтверждено: {items}"},
 # snapshots
 "snap.prep_fail": {"en": "The router could not prepare a backup", "ru": "Роутер не смог подготовить резервную копию"},
 "snap.no_archive": {"en": "Could not build the settings archive", "ru": "Не получилось собрать архив настроек"},
 "snap.required_missing": {"en": "Could not read {name} - refusing to continue", "ru": "Не удалось снять {name} - не продолжаю"},
 "snap.hash": {"en": "{name}: hash mismatch - copy damaged in transfer", "ru": "{name}: хэш не совпал - копия повреждена при передаче"},
 "snap.bad_archive": {"en": "The settings archive is unreadable or incomplete", "ru": "Архив настроек не читается или неполный"},
 "snap.none": {"en": "No snapshots found", "ru": "Снимков нет"},
 "snap.other_router": {"en": "This snapshot belongs to a different router - refusing to restore it here", "ru": "Этот снимок сделан с другого роутера - восстанавливать его здесь не буду"},
 "snap.restore_ok": {"en": "restored from snapshot {name}", "ru": "восстановлено из снимка {name}"},
 # maintenance
 "m.no_backend": {"en": "No VPN backend (Forkop/Podkop) is installed on this router", "ru": "На роутере не установлен VPN-компонент (Forkop/Podkop)"},
 # misc
 "secrets.warn": {"en": "THIS FILE IS SECRET: do not send it to the client or publish it.", "ru": "ФАЙЛ СЕКРЕТНЫЙ: не отправляйте клиенту и не публикуйте."},
}


def set_language(lang: str) -> None:
    global _lang
    _lang = lang if lang in ("ru", "en") else "en"


def get_language() -> str:
    return _lang


def t(key: str, **kw) -> str:
    entry = M.get(key)
    if entry is None:
        return key
    text = entry.get(_lang) or entry["en"]
    try:
        return text.format(**kw)
    except (KeyError, IndexError):
        return text
