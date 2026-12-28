# Custom Debloated GeckoView (Путь 2)

Сборка собственного `geckoview-quell-arm64-v8a.aar` из исходников Mozilla с вырезанным на уровне C++/Rust-компиляции шлаком (без единого урезания функций браузера).

## Что вырезается при компиляции
- `--enable-geckoview-lite` — вырезает **Glean SDK** (исчезает фоновый поток `glean.dispatche`).
- `--disable-crashreporter` — удаляет `libcrashhelper.so`, `libcrashtools.so`, сервис `:crashhelper` и Breakpad из `libxul.so`.
- `--disable-gecko-profiler` — убирает 3 потока `ProfilerChild` из `:gpu`, `:tab` и `:ext`.
- `MOZ_TELEMETRY_REPORTING=`, `MOZ_DATA_REPORTING=`, `MOZ_SERVICES_HEALTHREPORT=`, `MOZ_NORMANDY=` + `patch-gecko.py` — вырезает телеметрию, DAP/OHTTP, ML/AI и `amGleanDaily`.
- `android/strip_omni.py` — убирает `devtools`, `remote/marionette`, `ml/translations` и 96 неиспользуемых локалей/словарей переносов (оставляя `en-US`, `en-GB`, `ru`).

## Что сохраняется на 100%
Микрофон, камера, WebRTC, YouTube/HLS (ExoPlayer/Media3), Widevine DRM, WebAuthn/Passkeys (FIDO2), PDF.js, Chrome/Firefox расширения и их автообновления (`extensions.update.enabled`).

## Как собрать

### Вариант 1: GitHub Actions (без ПК)
1. Запушь репозиторий на GitHub.
2. Открой вкладку **Actions → Build Custom Debloated GeckoView (arm64-v8a) → Run workflow**.
3. Укажи версию Firefox (по умолчанию `162.0.2`, точно совпадает с API текущего GeckoView 162 в Quell) и дождись сборки.
4. Скачай артефакт `geckoview-quell-arm64-v8a-*.aar` на телефон.

### Вариант 2: Локально на ПК (Linux x86_64, 16+ ГБ RAM, 50+ ГБ SSD)
```bash
FIREFOX_VERSION=162.0.2 ./geckoview-custom/build-local.sh
```

## Как подставить собранный AAR в Quell на телефоне
```bash
./android/use_custom_geckoview.sh /storage/emulated/0/Download/geckoview-quell-arm64-v8a-162.0.2.aar
./android/build.sh
```

Откат обратно на стоковый GeckoView:
```bash
./android/use_custom_geckoview.sh --restore
./android/build.sh
```
