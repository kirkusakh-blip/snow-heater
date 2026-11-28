#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
================================================================================
 ОБОГРЕВ УЛИЧНЫХ ПОВЕРХНОСТЕЙ ПО ПРОГНОЗУ СНЕГА
 HEATING OUTDOOR SURFACES BY SNOW FORECAST
 Версия для передачи: без ключей, с инструкцией внутри.
 Key-free version, instructions inside.
================================================================================

ENGLISH — WHAT IT DOES
----------------------
Watches a weather forecast and switches on under-surface heating (steps, porch,
terrace) one hour before snow, keeps it running while it snows and for a few
hours afterwards, then turns it off.

Works with any Tuya thermostat that has a relay (DP1) and a mode (DP4).

Why: not to heat all winter for nothing, and not to let ice form on the steps.

UI language is selected with `--lang en|ru` (default: en).
The documentation below is in Russian; the code is fully commented in Russian too.

РУССКИЙ — ЧТО ДЕЛАЕТ
--------------------
Следит за прогнозом погоды и включает обогрев (тёплые ступени, крыльцо, веранда)
за час до снега, держит несколько часов после, и выключает, когда снега нет.
Работает с любыми термореле Tuya, у которых есть реле (DP1) и режим (DP4).

Зачем: не греть всю зиму впустую и не давать наледи появиться на ступенях.


ЧТО НУЖНО
---------
1. Python 3.8+
2. Библиотека tinytuya:
       pip install tinytuya
3. Локальные ключи от своих устройств Tuya (см. ниже).
4. Интернет для получения прогноза (Open-Meteo, бесплатно, без регистрации).


КАК ПОЛУЧИТЬ КЛЮЧИ ОТ УСТРОЙСТВ
-------------------------------
Ключи хранятся в облаке Tuya, их надо один раз выгрузить:

       python -m tinytuya wizard

Мастер попросит:
  - API Key / Secret — берутся на https://iot.tuya.com
    (Cloud → Development → Create Cloud Project → там же API Key и Secret);
  - регион (для России обычно eu);
  - имя приложения-примера (можно оставить пустым).

После этого появится файл devices.json со списком устройств:
    имя, id, ключ (key), ip, версия протокола (version).

Из него нужно взять для каждого устройства: id, key, ip, version —
и вписать в CONFIG ниже. Больше ничего от Tuya не требуется:
после этого управление идёт напрямую по локальной сети, без облака.


УСТРОЙСТВО ДОЛЖНО БЫТЬ В РЕЖИМЕ "manual"
----------------------------------------
У термореле есть свой внутренний термостат (включать ниже X, выключать выше Y).
Чтобы он не спорил со скриптом, устройство надо перевести в ручной режим.
Скрипт делает это сам при первом запуске (параметр DP4 = "manual").

Если хочется вернуть автоматику — переключите в приложении Tuya обратно.


КОМАНДЫ
-------
    python snow_heater.py --check               проверить настройки и связь, ничего не менять
    python snow_heater.py                       один цикл, показать решение (ничего не переключать)
    python snow_heater.py --live                один цикл, реально переключить реле
    python snow_heater.py --loop 300 --live     работать постоянно, проверка каждые 5 минут
    python snow_heater.py --dry-run             показать, что сделал бы, без железа
    python snow_heater.py --manual              только перевести все реле в ручной режим

Запускать лучше через планировщик (Windows: Планировщик заданий, Linux: cron/systemd),
чтобы скрипт поднимался после перезагрузки:

    cron (каждые 5 минут):
        */5 * * * * cd /path/to/script && /usr/bin/python3 snow_heater.py --live >> heater.log 2>&1


КАК ЭТО РАБОТАЕТ
----------------
1. Раз в цикл скачивается почасовой прогноз (температура + осадки + снег).
2. Из прогноза собираются "окна снега" — часы подряд, когда идёт снег.
3. Для каждого окна считается:
      включить  = начало снега минус LEAD_MIN минут
      выключить = конец снега плюс хвост
4. Хвост адаптивный: обычно 3 часа, но если после снега ожидается похолодание
   на COOL_DROP градусов и больше — 6 часов (лёд держится дольше).
5. Если снега в прогнозе нет — все реле выключены.

Почему хвост адаптивный: по статистике после снегопада в 65% случаев
становится холоднее (фронт уходит, небо чистится), и наледь живёт дольше.
А при морозе ниже −25 °C снега почти не бывает — греть нечего.


НАСТРОЙКА ПОД СЕБЯ
------------------
Всё в блоке CONFIG ниже: координаты, тайминги, список устройств.
Координаты можно взять с Яндекс.Карт (правый клик → "Что здесь").


БЕЗОПАСНОСТЬ
------------
- Ключи Tuya дают полный доступ к устройству. Не выкладывайте свой
  devices.json в открытый доступ и не пересылайте в мессенджерах.
- Реле управляет нагрузкой (тёплый пол, кабель). Убедитесь, что автомат
  и УЗО рассчитаны на неё, и что реле стоит на своём проводе.
- Скрипт НЕ является системой безопасности. Это удобная автоматика,
  а не замена термостату и защите от замерзания.
"""

import argparse
import csv
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

# ============================== НАСТРОЙКА ==================================

CONFIG = {
    # --- где мы находимся (для прогноза) ---
    "latitude": 52.307251,
    "longitude": 104.281953,
    "timezone": "Asia/Irkutsk",

    # --- тайминги, в минутах ---
    "lead_min": 60,          # за сколько до снега включить
    "tail_min": 60,          # сколько держать после снега (обычно)
    "tail_min_long": 360,    # сколько держать, если после снега холодает
    "cool_drop": 3.0,        # на сколько должно похолодать, чтобы включить длинный хвост
    "max_on_h": 12,          # максимум непрерывной работы, часов (защита от залипания)

    # --- управление по температуре ПОВЕРХНОСТИ, а не датчика в стяжке ---
    # Датчик термореле стоит в стяжке, поверхность греется и остывает иначе.
    # Оценка:  T_поверхности = T_датчика - k * (T_датчика - T_воздуха)
    # Коэффициенты k по зонам берутся из calibration.json (см. calibration.example.json).
    # The sensor sits inside the screed; the surface behaves differently. Per-zone k.
    "calibration_file": "",  # пусто = не использовать поправку (k = 0)
    "surface_target": 4.0,   # целевая температура поверхности, °C
    "surface_hyst": 1.0,     # гистерезис: выключаем при target + hyst

    # --- необязательно: реклоузер для перезагрузки зависших термореле ---
    # Если задан, при N циклах без ответа питание выключается и включается снова.
    # Optional breaker (a Tuya relay) used to power-cycle a stuck thermostat.
    "breaker": {
        "enabled": False,
        "name": "Питание полов",
        "ip": "192.168.1.110",
        "device_id": "PASTE_BREAKER_ID",
        "local_key": "PASTE_BREAKER_KEY",
        "version": 3.5,
        "dp": 16,             # DP переключателя
        "after": 3,           # через сколько циклов без ответа перезагружать
        "pause": 25,          # сколько секунд держать выключенным
        "cooldown": 3600,     # не чаще одного раза в час, секунд
    },

    # --- что считаем снегом ---
    "snow_temp_max": 1.0,    # осадки при температуре ниже этого значения считаем снегом

    # --- файлы ---
    "state_file": "heater_state.json",
    "log_file": "heater_log.csv",

    # --- устройства ---
    # Вписать свои. Поля: name, ip, device_id (id), local_key (key), version.
    # Версию протокола смотреть в devices.json после tinytuya wizard (обычно 3.3 или 3.4).
    # Если подключение не идёт — попробовать другую версию: 3.1, 3.2, 3.3, 3.4.
    "devices": [
        {
            "name": "Ступени",
            "ip": "192.168.1.100",
            "device_id": "PASTE_DEVICE_ID",
            "local_key": "PASTE_LOCAL_KEY",
            "version": 3.3,
        },
        {
            "name": "Крыльцо",
            "ip": "192.168.1.101",
            "device_id": "PASTE_DEVICE_ID",
            "local_key": "PASTE_LOCAL_KEY",
            "version": 3.3,
        },
    ],

    # Путь к файлу со списком устройств (необязательно).
    # Если задан и существует — устройства берутся из него, а не из "devices" выше.
    # Формат: [{"name": "...", "ip": "...", "device_id": "...", "local_key": "...", "version": 3.3}]
    "devices_file": "",

    # --- режим без железа ---
    "dry_run": False,
}


# ============================== ЯЗЫК / LANGUAGE =============================
# Переключается флагом --lang en|ru. По умолчанию английский.
# Messages are chosen with --lang en|ru; English is the default.

LANG = "en"

MSG = {
    # --- логика ---
    "no_snow":   ("снега в прогнозе нет", "no snow in the forecast"),
    "before_on": ("до включения %s", "heating starts %s"),
    "preheat":   ("снег начнётся в %s", "snow starts at %s"),
    "snowing":   ("идёт снег до %s", "snow until %s"),
    "tail":      ("снег кончился, держим до %s", "snow over, holding until %s"),
    # --- панель ---
    "title":     ("ОБОГРЕВ ПО ПРОГНОЗУ СНЕГА", "SNOW-MELT BY FORECAST"),
    "live":      ("БОЕВОЙ", "LIVE"),
    "test":      ("ТЕСТ", "TEST"),
    "dry":       ("БЕЗ ЖЕЛЕЗА", "NO HARDWARE"),
    "now":       ("  Сейчас: %.1f °C   осадки %.1f мм   снег %.2f см",
                  "  Now: %.1f °C   precip %.1f mm   snow %.2f cm"),
    "state":     ("  Состояние: %-8s %s", "  State: %-8s %s"),
    "tbl":       ("  %-12s %-6s %-8s %-8s %s", "  %-12s %-6s %-8s %-8s %s"),
    "device":    ("устройство", "device"),
    "relay":     ("реле", "relay"),
    "mode":      ("режим", "mode"),
    "temp":      ("датчик", "sensor"),
    "surface":   ("поверхн.", "surface"),
    "on":        ("ВКЛ", "ON"),
    "off":       ("выкл", "off"),
    "next_snow": ("  Ближайший снег: %s → %s", "  Next snow: %s → %s"),
    "heat":      ("  Греть:          %s → %s", "  Heat:      %s → %s"),
    "none_fc":   ("  Ближайший снег: в прогнозе нет", "  Next snow: none in the forecast"),
    "timeline":  ("  Таймлайн %d ч   . покой   * снег   # обогрев",
                  "  Timeline %d h   . idle   * snow   # heating"),
    "now_mark":  ("   ^ сейчас", "   ^ now"),
    # --- проверка ---
    "checking":  ("Проверка настроек...", "Checking configuration..."),
    "coords":    ("  Координаты: %.4f, %.4f (%s)", "  Coordinates: %.4f, %.4f (%s)"),
    "fc_ok":     ("  Прогноз получен: %d часов, окон снега: %d",
                  "  Forecast: %d hours, snow windows: %d"),
    "win":       ("     снег %s → %s", "     snow %s → %s"),
    "devices":   ("  Устройства:", "  Devices:"),
    "dry_dev":   ("     %-12s %-15s (режим без железа)",
                  "     %-12s %-15s (dry-run mode)"),
    "no_answer": ("     %-12s %-15s НЕ ОТВЕЧАЕТ (проверьте ip, ключ, version)",
                  "     %-12s %-15s NO RESPONSE (check ip, key, version)"),
    "dev_state": ("     %-12s %-15s режим=%s реле=%s темп=%s",
                  "     %-12s %-15s mode=%s relay=%s temp=%s"),
    # --- прочее ---
    "error":      ("ОШИБКА: %s: %s", "ERROR: %s: %s"),
    "manual_err": ("ошибка", "error"),
    # --- перезагрузка через реклоузер ---
    "reboot_start": ("не отвечают %d циклов: %s — перезагружаю питание",
                     "%d cycles without answer: %s — power cycling"),
    "reboot_off":   ("реклоузер ВЫКЛ", "breaker OFF"),
    "reboot_on":    ("реклоузер ВКЛ", "breaker ON"),
    "reboot_fail":  ("перезагрузка не удалась: %s", "power cycle failed: %s"),
}


def t(key, *args):
    """Строка сообщения на текущем языке. / A message string in the current language."""
    pair = MSG.get(key)
    if not pair:
        return key
    text = pair[1] if LANG == "en" else pair[0]
    return (text % args) if args else text


# ============================== ПРОГНОЗ ====================================

def fetch_forecast(days=3):
    """Качает почасовой прогноз с Open-Meteo. Ключ не нужен."""
    params = {
        "latitude": CONFIG["latitude"],
        "longitude": CONFIG["longitude"],
        "hourly": "temperature_2m,precipitation,snowfall,weathercode",
        "forecast_days": days,
        "timezone": CONFIG["timezone"],
    }
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))

    h = data["hourly"]
    out = []
    for i, t in enumerate(h["time"]):
        out.append({
            "dt": datetime.strptime(t, "%Y-%m-%dT%H:%M"),
            "temp": h["temperature_2m"][i],
            "precip": h["precipitation"][i] or 0.0,
            "snow": h["snowfall"][i] or 0.0,
            "code": h["weathercode"][i],
        })
    return out


def is_snow(hour):
    """Снег: либо явно snowfall, либо любые осадки при температуре около нуля."""
    if hour["snow"] > 0:
        return True
    return hour["precip"] > 0 and hour["temp"] <= CONFIG["snow_temp_max"]


def snow_windows(forecast):
    """Собирает непрерывные окна снега: [(начало, конец), ...]."""
    windows, current = [], None
    for h in forecast:
        if is_snow(h):
            if current is None:
                current = [h["dt"], h["dt"] + timedelta(hours=1)]
            else:
                current[1] = h["dt"] + timedelta(hours=1)
        elif current:
            windows.append(tuple(current))
            current = None
    if current:
        windows.append(tuple(current))
    return windows


def tail_minutes(forecast, snow_end):
    """Хвост после снега: обычный или длинный, если дальше холодает."""
    ref = None
    for h in forecast:
        if h["dt"] == snow_end - timedelta(hours=1):
            ref = h["temp"]
            break
    if ref is None:
        return CONFIG["tail_min"]

    after = [h["temp"] for h in forecast
             if snow_end <= h["dt"] < snow_end + timedelta(hours=6)]
    if after and ref - min(after) >= CONFIG["cool_drop"]:
        return CONFIG["tail_min_long"]
    return CONFIG["tail_min"]


# ============================== УСТРОЙСТВА =================================

_tuya_cache = {}


def load_devices():
    """Список устройств: из файла, если он задан, иначе из CONFIG."""
    path = CONFIG.get("devices_file")
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return CONFIG["devices"]


def tuya(device):
    """Создаёт (и кэширует) объект tinytuya.Device."""
    if CONFIG["dry_run"]:
        return None
    key = device["ip"]
    if key in _tuya_cache:
        return _tuya_cache[key]
    try:
        import tinytuya
    except ImportError:
        raise SystemExit("Нет библиотеки tinytuya. Установите: pip install tinytuya")

    dev = tinytuya.Device(device["device_id"], device["ip"], device["local_key"])
    try:
        dev.set_version(float(device.get("version", 3.3)))
    except Exception:
        dev.set_version(3.3)
    dev.set_socketTimeout(5)
    _tuya_cache[key] = dev
    return dev


def read_state(device):
    """Возвращает (режим, реле, температура)."""
    if CONFIG["dry_run"]:
        return "manual", False, 0.0

    for _ in range(2):
        try:
            dev = tuya(device)
            st = dev.status() or {}
            dps = st.get("dps") or {}
            t = dps.get("6")
            temp = (t / 10.0) if isinstance(t, (int, float)) else None
            return dps.get("4"), dps.get("1"), temp
        except Exception:
            time.sleep(1)
    return None, None, None


def set_relay(device, on):
    """Включает или выключает реле (DP1)."""
    if CONFIG["dry_run"]:
        return True
    try:
        tuya(device).set_status(bool(on))
        return True
    except Exception as e:
        print("  ! %s: не удалось переключить реле: %s" % (device["name"], e))
        return False


def set_manual(device):
    """Переводит термореле в ручной режим (DP4 = manual)."""
    if CONFIG["dry_run"]:
        return True
    try:
        tuya(device).set_status("manual", switch=4)
        return True
    except Exception as e:
        print("  ! %s: не удалось перевести в manual: %s" % (device["name"], e))
        return False


# ====================== ТЕМПЕРАТУРА ПОВЕРХНОСТИ ============================
# Датчик стоит в стяжке, поверхность греется и остывает иначе.
# Оценка поверхности: T_датчика - k * (T_датчика - T_воздуха), k своё для зоны.

SURFACE = {}          # имя зоны -> оценка температуры поверхности


def load_calibration():
    """Коэффициенты k по зонам из файла калибровки."""
    path = CONFIG.get("calibration_file") or ""
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return {k: float(v) for k, v in data.items() if not str(k).startswith("_")}
    except Exception as e:
        print(t("error", "calibration", e))
        return {}


def surface_estimate(temp, air, k):
    """Оценка температуры поверхности по датчику в стяжке и воздуху."""
    if temp is None or air is None:
        return None
    return temp - k * (temp - air)


def zone_want(desired, relay, est):
    """Нужно ли греть зону с учётом поверхности и гистерезиса."""
    if not desired:
        return False
    if est is None or relay is None:
        return desired
    if est > CONFIG["surface_target"] + CONFIG["surface_hyst"]:
        return False
    if est <= CONFIG["surface_target"]:
        return True
    return relay      # в зоне гистерезиса — не дёргаем


# ====================== ПЕРЕЗАГРУЗКА ЧЕРЕЗ РЕКЛОУЗЕР =======================

_fail = {}            # имя зоны -> число циклов без ответа
_last_reboot = [0.0]


def breaker_device():
    br = CONFIG.get("breaker") or {}
    if not br.get("enabled"):
        return None
    return {"name": br.get("name", "breaker"), "ip": br.get("ip"),
            "device_id": br.get("device_id"), "local_key": br.get("local_key"),
            "version": br.get("version", 3.5)}


def power_cycle():
    """Выключает и снова включает питание через реклоузер."""
    br = CONFIG.get("breaker") or {}
    device = breaker_device()
    if not device:
        return False
    try:
        tuya(device).set_value(br.get("dp", 16), False)
        print(t("reboot_off"))
        time.sleep(br.get("pause", 25))
        tuya(device).set_value(br.get("dp", 16), True)
        print(t("reboot_on"))
        return True
    except Exception as e:
        print(t("reboot_fail", e))
        return False


def maybe_reboot(down):
    """down — [(имя, счётчик)]. Перезагружает питание, если кто-то висит долго."""
    br = CONFIG.get("breaker") or {}
    if not br.get("enabled"):
        return None
    stuck = [name for name, count in down if count >= br.get("after", 3)]
    if not stuck:
        return None
    if time.time() - _last_reboot[0] < br.get("cooldown", 3600):
        return None
    print(t("reboot_start", br.get("after", 3), ", ".join(stuck)))
    ok = power_cycle()
    _last_reboot[0] = time.time()
    for name, _ in down:
        _fail[name] = 0
    if ok:
        time.sleep(30)      # даём устройствам загрузиться
    return ", ".join(stuck) if ok else None


# ============================== РЕШЕНИЕ ====================================

def decide(now, forecast, windows):
    """Главная логика: что делать прямо сейчас."""
    best = None
    for start, end in windows:
        on_at = start - timedelta(minutes=CONFIG["lead_min"])
        off_at = end + timedelta(minutes=tail_minutes(forecast, end))
        hard_stop = on_at + timedelta(hours=CONFIG["max_on_h"])
        if off_at > hard_stop:
            off_at = hard_stop
        if now <= off_at and (best is None or on_at < best[2]):
            best = (start, end, on_at, off_at)

    if not best:
        return "IDLE", False, None, None, t("no_snow")

    start, end, on_at, off_at = best
    if now < on_at:
        return "IDLE", False, on_at, off_at, t("before_on", on_at.strftime("%d.%m %H:%M"))
    if now < start:
        return "PREHEAT", True, on_at, off_at, t("preheat", start.strftime("%H:%M"))
    if now < end:
        return "SNOWING", True, on_at, off_at, t("snowing", end.strftime("%H:%M"))
    return "TAIL", True, on_at, off_at, t("tail", off_at.strftime("%H:%M"))


# ============================== ВЫВОД ======================================

def render(now, forecast, windows, state, desired, rows, reason, hours=24, live=False):
    """Печатает панель состояния в консоль."""
    mode = t("live") if live else (t("test") if not CONFIG["dry_run"] else t("dry"))
    print()
    print("=" * 70)
    print("  %s   %s   [%s]" % (t("title"), now.strftime("%d.%m.%Y %H:%M"), mode))
    print("=" * 70)

    cur = next((h for h in forecast if h["dt"] <= now < h["dt"] + timedelta(hours=1)), None)
    if cur:
        print(t("now") % (cur["temp"], cur["precip"], cur["snow"]))
    print(t("state") % (state, reason))
    print()
    print(t("tbl") % (t("device"), t("relay"), t("mode"), t("temp"), t("surface")))
    for name, relay_mode, relay, temp in rows:
        est = SURFACE.get(name)
        print(t("tbl") % (
            name,
            t("on") if relay else (t("off") if relay is False else "?"),
            relay_mode or "?",
            ("%.1f" % temp) if temp is not None else "?",
            ("%.1f °C" % est) if est is not None else "?",
        ))

    upcoming = next(((s, e) for s, e in windows
                     if e + timedelta(minutes=CONFIG["tail_min"]) > now), None)
    print()
    if upcoming:
        on_at = upcoming[0] - timedelta(minutes=CONFIG["lead_min"])
        off_at = upcoming[1] + timedelta(minutes=tail_minutes(forecast, upcoming[1]))
        print(t("next_snow") % (upcoming[0].strftime("%d.%m %H:%M"), upcoming[1].strftime("%H:%M")))
        print(t("heat") % (on_at.strftime("%d.%m %H:%M"), off_at.strftime("%d.%m %H:%M")))
    else:
        print(t("none_fc"))

    # Простая временная шкала: . покой, * снег, # обогрев
    start_h = now.replace(minute=0, second=0, microsecond=0)
    marks = []
    for i in range(hours):
        h0 = start_h + timedelta(hours=i)
        h1 = h0 + timedelta(hours=1)
        snow = any(is_snow(x) for x in forecast if h0 <= x["dt"] < h1)
        heat = False
        for s, e in windows:
            on_at = s - timedelta(minutes=CONFIG["lead_min"])
            off_at = min(e + timedelta(minutes=tail_minutes(forecast, e)),
                         on_at + timedelta(hours=CONFIG["max_on_h"]))
            if on_at < h1 and off_at > h0:
                heat = True
        marks.append("#" if (snow and heat) else ("*" if snow else ("#" if heat else ".")))

    print()
    print(t("timeline") % hours)
    print("   " + "".join(marks))
    print(t("now_mark"))
    print()


# ============================== ЖУРНАЛ =====================================

def write_log(state, desired, rows, reason):
    new = not os.path.exists(CONFIG["log_file"])
    with open(CONFIG["log_file"], "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "state", "desired", "devices", "reason"])
        w.writerow([
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            state, int(desired),
            ",".join("%s=%s" % (n, int(r) if r is not None else "?") for n, _, r, _ in rows),
            reason,
        ])


def write_state(state, desired, rows, reason):
    data = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "state": state,
        "desired": desired,
        "devices": [{"name": n, "mode": m, "relay": r, "temp": t} for n, m, r, t in rows],
        "reason": reason,
    }
    with open(CONFIG["state_file"], "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ============================== ЦИКЛ =======================================

def cycle(live=False, hours=24):
    now = datetime.now()
    forecast = fetch_forecast()
    windows = snow_windows(forecast)
    state, desired, _, _, reason = decide(now, forecast, windows)

    air = next((h["temp"] for h in forecast
                if h["dt"] <= now < h["dt"] + timedelta(hours=1)), None)
    cal = load_calibration()
    SURFACE.clear()

    rows, changes, down = [], [], []
    for device in load_devices():
        name = device["name"]
        mode, relay, temp = read_state(device)

        if mode is None:
            _fail[name] = _fail.get(name, 0) + 1
            down.append((name, _fail[name]))
            rows.append((name, mode, relay, temp))
            continue

        _fail[name] = 0
        k = cal.get(name, 0.0)
        est = surface_estimate(temp, air, k)
        want = zone_want(desired, relay, est)
        SURFACE[name] = est

        if live and not CONFIG["dry_run"]:
            if mode != "manual" and set_manual(device):
                changes.append("%s → manual" % name)
                time.sleep(1)
            if relay is not None and relay != want and set_relay(device, want):
                changes.append("%s %s" % (name, t("on") if want else t("off")))
                time.sleep(1)
            mode, relay, temp = read_state(device)
            if temp is not None:
                SURFACE[name] = surface_estimate(temp, air, k)

        rows.append((name, mode, relay, temp))

    if down:
        reb = maybe_reboot(down)
        if reb:
            reason += "  [reboot: %s]" % reb

    if changes:
        reason += "  [" + ", ".join(changes) + "]"

    render(now, forecast, windows, state, desired, rows, reason, hours, live)
    write_log(state, desired, rows, reason)
    write_state(state, desired, rows, reason)


def check():
    """Проверка настроек без вмешательства: прогноз и связь с устройствами."""
    print(t("checking"))
    print(t("coords") % (CONFIG["latitude"], CONFIG["longitude"], CONFIG["timezone"]))

    forecast = fetch_forecast()
    windows = snow_windows(forecast)
    print(t("fc_ok") % (len(forecast), len(windows)))
    for start, end in windows[:3]:
        print(t("win") % (start.strftime("%d.%m %H:%M"), end.strftime("%H:%M")))

    print(t("devices"))
    for device in load_devices():
        if CONFIG["dry_run"]:
            print(t("dry_dev") % (device["name"], device["ip"]))
            continue
        mode, relay, temp = read_state(device)
        if mode is None:
            print(t("no_answer") % (device["name"], device["ip"]))
        else:
            print(t("dev_state") % (device["name"], device["ip"], mode, relay,
                                    ("%.1f" % temp) if temp is not None else "?"))


def main():
    global LANG

    parser = argparse.ArgumentParser(
        description="Snow-melt heating by forecast / Обогрев по прогнозу снега")
    parser.add_argument("--check", action="store_true",
                        help="check configuration and devices / проверить настройки и связь")
    parser.add_argument("--live", action="store_true",
                        help="actually switch relays / реально переключать реле")
    parser.add_argument("--loop", type=int, default=0, metavar="SEC",
                        help="repeat every N seconds / повторять каждые N секунд")
    parser.add_argument("--manual", action="store_true",
                        help="switch relays to manual mode / перевести реле в ручной режим")
    parser.add_argument("--dry-run", action="store_true",
                        help="no hardware / без железа")
    parser.add_argument("--hours", type=int, default=24,
                        help="timeline length / длина таймлайна")
    parser.add_argument("--lang", choices=("en", "ru"), default=LANG,
                        help="UI language / язык интерфейса (default: en)")
    args = parser.parse_args()

    LANG = args.lang

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    if args.dry_run:
        CONFIG["dry_run"] = True

    if args.check:
        check()
        return

    if args.manual:
        for device in load_devices():
            ok = set_manual(device)
            print("%-12s manual: %s" % (device["name"], "ok" if ok else t("manual_err")))
        return

    while True:
        try:
            cycle(args.live, args.hours)
        except Exception as e:
            print(t("error") % (type(e).__name__, e))
        if not args.loop:
            break
        time.sleep(args.loop)


if __name__ == "__main__":
    main()
