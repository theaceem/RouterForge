# ForgeRouter
  A Python utility that can help you to make VPN on your router.

  ![RouterForge Interface](https://cdn.discordapp.com/attachments/1553747651667689533/1575584735902564512/image.png?ex=6b09d121&is=6b087fa1&hm=742c669dac869609ad9112967a75d805db35875c176581e7d27b6069d58f90f7&)

## NOTE! RouterForge is unstable. If you want to use programm - wait version on Forkop.
  
<details>
 <summary>Инструкция на русском</summary>
  Запуск

1. Установите **Python 3.10+** с официального сайта [python.org](https://python.org) *(при установке обязательно отметьте **Add to PATH** и оставьте включённым компонент **tcl/tk**)*.
2. Запустите файл `start.bat` двойным кликом. При первом запуске программа сама установит библиотеку `paramiko` *(потребуется доступ в интернет на ПК)*.

---

## Подготовка роутера *(для каждого нового устройства)*

* **Состояние прошивки:** роутер с установленной **OpenWrt 25.x** ИЛИ в состоянии «OpenWrt в памяти» после XMiR — постоянную прошивку программа установит сама *(подробнее — в файле `ИНСТРУКЦИЯ.txt`)*.
* **Подключение кабелей:**
  * **ПК** — патч-кордом в **LAN-порт** настраиваемого роутера.
  * **WAN-порт** роутера — патч-кордом в домашний роутер или интернет-кабель *(роутеру нужен интернет для скачивания установщика Podkop)*.
* **Конфигурация VPN:** для каждого клиента используйте свой VPN-сервер или индивидуальную ссылку.

---

## Поля интерфейса

* **Подписка:** прямая ссылка `vless://…` или URL подписки. 
  > *Примечание:* Если ссылок несколько — программа берёт `TCP+Reality`, а `xHTTP` отбрасывает (Podkop его не поддерживает).
* **Модель роутера:** режим «Определить автоматически» или выбор из списка.
  * Если выбрана одна модель, а подключена другая — программа **ничего не меняет и останавливается**.
  * Кнопка **«Определить»** только считывает модель и подставляет её в поле.
* **Пароль роутера:** текущий `root`-пароль. У свежего OpenWrt пароль пустой — оставьте поле пустым.
* **Название сети:** SSID будущей Wi-Fi сети (задаётся одно имя на диапазоны 2.4 и 5 ГГц).
* **Пароль сети:** от 8 до 63 символов — латиница, цифры и знаки (требование WPA2).
* **Дополнительно:**
  * **IP роутера:** по умолчанию ищет сам (сначала `192.168.1.1`, затем `192.168.50.1`).
  * **Галочка «случайный root-пароль»:** включена по умолчанию.

---

## Что делает программа *(по порядку)*

> *На экране отображается общий таймер и время выполнения каждого этапа.*

1. **Подключение по SSH.**
2. **Определение платы**, проверка OpenWrt 25.x и свободного места.
3. **Резервная копия «до»:** настройки (`sysupgrade -b`), `uci export`, список пакетов и раздел `Factory`. 
   > *Проверка целостности:* Каждый файл сверяется по SHA-256 с роутера, архив открывается и проверяется. **Если копия не прошла проверку — НИЧЕГО не меняется.**
4. **Настройка LAN:** перевод на `192.168.50.1/24` (чтобы не конфликтовать с домашней сетью `192.168.1.x`).
5. **Синхронизация времени:** часы роутера = часы ПК, часовой пояс `Europe/Moscow` (MSK-3), NTP включён.
6. **Проверка интернета** и установка Podkop официальным установщиком.
7. **Настройка Podkop:** добавление вашей VLESS-ссылки, направление всего LAN через VPN, 130+ российских доменов — напрямую *(список находится в `exclusions_ru.txt` — его можно редактировать)*.
8. **Настройка Wi-Fi:** страна `RU`, шифрование `WPA2`, оба диапазона (2.4 и 5 ГГц).
9. **Новый `root`-пароль** (проверяется повторным входом).
10. **Перезапуск** служб Podkop и Wi-Fi.
11. **Финальная проверка:** запись ссылки/SSID/пароля побайтно по хэшам, служба `sing-box` запущена, Wi-Fi поднят, выход ПК = IP вашего VPN-сервера.
12. **Резервная копия «после».**
13. **Отчёт.**

---

## Где лежит результат

Файлы сохраняются в папку пользователя → `RouterForge` *(например, `C:\Users\Имя\RouterForge`)*.

```text
RouterForge/
├── journal.csv                        # Одна строка на роутер (открывается в Excel): дата, сеть, MAC, статус…
└── clients/
    └── <дата_время_сеть>/
        ├── backup_before/             # config.tar.gz, uci-export.txt, packages.txt, factory.bin, manifest.json
        ├── backup_after/              # config.tar.gz, uci-export.txt, packages.txt, factory.bin, manifest.json
        ├── report.txt / report.json   # Этапы со временем начала/конца (МСК), версии, проверки (без секретов)
        └── secrets.txt                # Wi-Fi, root-пароль, VPN-ссылка
```

---

## Важно о безопасности

* **Конфиденциальность:** Бэкапы и `secrets.txt` содержат VPN-ссылку, пароль Wi-Fi и хэш `root`-пароля. Храните папку на личном диске и не публикуйте.
* **Интернет-соединения:** Программа ничего не отправляет в интернет, кроме запросов на **GitHub** *(установщик Podkop — делает сам роутер)* и **api.ipify.org** *(проверка выхода ПК)*.
* **SSH-ключи:** SSH-ключи хоста не проверяются, так как работа идёт по проводу напрямую в роутер.

---

## Если что-то пошло не так

* **«Роутер не отвечает»:** 
  * Проверьте, что кабель вставлен в **LAN**.
  * Подождите минуту после включения роутера.
  * Убедитесь, что на ПК получен адрес `192.168.1.x` или `192.168.50.x` (при необходимости выполните `ipconfig /renew`).
* **После смены подсети ПК не видит `192.168.50.1`:** 
  * Выдерните и вставьте сетевой кабель, затем нажмите **«Запустить»** снова — уже сделанные шаги повторно ничего не ломают.
* **Откат:** 
  * Скопируйте `backup_before\config.tar.gz` на роутер (через `scp` или WinSCP в `/tmp`) и выполните команду:
    ```bash
    sysupgrade -r /tmp/config.tar.gz && reboot
    ```
* **Нет интернета у роутера:** 
  * Этап «Интернет» остановится ещё до установки; на роутере ничего не сломано.

---

## Ограничения версии 1.1

* **Поддерживаемые модели:** Только **Xiaomi AX3000T** на **OpenWrt 25.x** (`ubootmod` — сознательный отказ). Новые модели добавляются в `PROFILES` в файле `rf_core.py` после проверки на живом экземпляре.
* **Доступ к заводской прошивке (XMiR):** выполняется вручную *(см. `ИНСТРУКЦИЯ.txt`, раздел 5)*; всё остальное, включая постоянную прошивку OpenWrt, программа делает сама.
* **Проверка логики:** логика работы проверена на эмуляторе роутера; первый запуск обязательно сделайте на своём роутере и посмотрите отчёт.
  </details>

<details>
  <summary>English user guide</summary>

## Launch

1. Install **Python 3.10+** from the official website [python.org](https://python.org) *(during installation, be sure to check **Add to PATH** and keep the **tcl/tk** component enabled)*.
2. Double-click `start.bat` to launch. On the first run, the program will automatically install the `paramiko` library *(an internet connection on the PC is required)*.

---

## Router Preparation *(for each new device)*

* **Firmware state:** A router with **OpenWrt 25.x** already installed OR in the "OpenWrt in RAM" state after XMiR — the program will flash the permanent firmware automatically *(see `ИНСТРУКЦИЯ.txt` for details)*.
* **Cable connections:**
  * **PC** — connect via Ethernet patch cord to a **LAN port** of the target router.
  * **WAN port** of the router — connect via patch cord to your home router or internet cable *(the router needs internet access to download the Podkop installer)*.
* **VPN configuration:** Use a dedicated VPN server or an individual link for each client.

---

## Interface Fields

* **Subscription:** Direct `vless://…` link or subscription URL. 
  > *Note:* If there are multiple links, the program selects `TCP+Reality` and discards `xHTTP` (as Podkop does not support it).
* **Router model:** "Auto-detect" mode or manual selection from the list.
  * If one model is selected, but a different one is connected — the program **makes no changes and stops**.
  * The **"Detect"** button only reads the model and fills it into the field.
* **Router password:** Current `root` password. On a fresh OpenWrt installation, it is empty — leave this field blank.
* **Network name:** SSID of the future Wi-Fi network (a single name is set for both 2.4 GHz and 5 GHz bands).
* **Network password:** 8 to 63 characters — Latin letters, digits, and symbols (WPA2 requirement).
* **Advanced:**
  * **Router IP:** Auto-detected by default (checks `192.168.1.1` first, then `192.168.50.1`).
  * **"Random root password" checkbox:** Enabled by default.

---

## What the Program Does *(step-by-step)*

> *The screen displays a total timer and the duration of each stage in real time.*

1. **Connect via SSH.**
2. **Board detection**, checking for OpenWrt 25.x and available storage space.
3. **"Before" backup:** Settings (`sysupgrade -b`), `uci export`, list of installed packages, and the `Factory` partition. 
   > *Integrity check:* Every file is verified against its SHA-256 checksum on the router, and the archive is extracted and tested. **If the backup fails verification — NOTHING is modified.**
4. **LAN configuration:** Switch to `192.168.50.1/24` (to avoid IP conflicts with a `192.168.1.x` home network).
5. **Time synchronization:** Sync router clock with PC clock, set timezone to `Europe/Moscow` (MSK-3), enable NTP.
6. **Internet check** and installation of Podkop using the official installer.
7. **Podkop configuration:** Add your VLESS link, route all LAN traffic through the VPN, bypass VPN for 130+ Russian domains *(the list is stored in `exclusions_ru.txt` and can be edited manually)*.
8. **Wi-Fi configuration:** Country code `RU`, `WPA2` encryption, both bands (2.4 GHz and 5 GHz).
9. **New `root` password** (verified by re-logging in).
10. **Restart** Podkop and Wi-Fi services.
11. **Final verification:** Byte-for-byte hash verification of the written link/SSID/password, confirm `sing-box` is running, Wi-Fi is up, and PC external IP matches your VPN server IP.
12. **"After" backup.**
13. **Generate report.**

---

## Where Results Are Saved

All files are saved to the user directory → `RouterForge` *(e.g., `C:\Users\Username\RouterForge`)*.

```text
RouterForge/
├── journal.csv                        # One row per router (opens in Excel): date, network, MAC, status…
└── clients/
    └── <date_time_network>/
        ├── backup_before/             # config.tar.gz, uci-export.txt, packages.txt, factory.bin, manifest.json
        ├── backup_after/              # config.tar.gz, uci-export.txt, packages.txt, factory.bin, manifest.json
        ├── report.txt / report.json   # Stages with start/end times (MSK), versions, check results (no secrets)
        └── secrets.txt                # Wi-Fi password, root password, VPN link
```

---

## Security Notice

* **Confidentiality:** Backups and `secrets.txt` contain your VPN link, Wi-Fi password, and `root` password hash. Keep this folder on a personal drive and never publish it.
* **Network activity:** The program sends no data to the internet, except for requests to **GitHub** *(Podkop installer — executed by the router itself)* and **api.ipify.org** *(PC external IP check)*.
* **SSH host keys:** Host key verification is disabled, as the setup is performed over a direct wired connection to the router.

---

## Troubleshooting

* **"Router not responding":** 
  * Make sure the Ethernet cable is plugged into a **LAN** port.
  * Wait one minute after powering on the router.
  * Ensure your PC has obtained an IP address in the `192.168.1.x` or `192.168.50.x` subnet (run `ipconfig /renew` if needed).
* **PC does not see `192.168.50.1` after subnet change:** 
  * Unplug and re-plug the Ethernet cable, then click **"Start"** again — already completed steps will not break anything when re-run.
* **Rollback:** 
  * Copy `backup_before\config.tar.gz` to the router (via `scp` or WinSCP into `/tmp`) and run:
    ```bash
    sysupgrade -r /tmp/config.tar.gz && reboot
    ```
* **Router has no internet access:** 
  * The "Internet" stage will stop before installing anything; the router remains intact.

---

## Version 1.1 Limitations

* **Supported models:** Only **Xiaomi AX3000T** running **OpenWrt 25.x** (`ubootmod` is intentionally rejected). New models are added to `PROFILES` in `rf_core.py` after testing on physical hardware.
* **Stock firmware access (XMiR):** Performed manually *(see `ИНСТРУКЦИЯ.txt`, Section 5)*; everything else, including flashing permanent OpenWrt firmware, is handled automatically by the program.
* **Logic testing:** The workflow has been tested on a router emulator; perform your first run on your own test router and review the report.

</details>
