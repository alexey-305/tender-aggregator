# ============================================================================
# TenderOS — запуск всех процессов одной командой.
# Каждый процесс поднимается в своём ОТДЕЛЬНОМ окне (так и должно быть —
# если что-то упадёт, видно в каком именно окне и почему), но вбивать команды
# руками в каждое окно больше не нужно.
#
# 2026-12-03: добавлены шаги 5/6/7 — Redis (брокер Celery) и Celery
# worker+beat. Без них sync_all_task (автообновление 44-ФЗ/223-ФЗ каждые
# 15 минут) НЕ ЗАПУСКАЕТСЯ САМ — раньше данные обновлялись только вручную
# разовыми `python -m app.sync <code>`, это и было причиной "все закупки
# старые". Redis здесь — Memurai Developer (portable, НЕ требует админских
# прав и установки службы) — https://community.chocolatey.org/packages/
# memurai-developer.portable (лицензия: бесплатно для разработки/теста, НЕ
# для продакшена — см. README, раздел "2026-12-03").
#
# Перед первым использованием поправь пути ниже под свою машину (PATHS).
# Запуск: находясь в любой папке, в PowerShell:
#     .\start-all.ps1
# ============================================================================

# ---- ПУТИ (поправь один раз под себя) -------------------------------------
$PgBin      = "C:\Users\tender.GK\Documents\pgsql\pgsql\bin"
$PgData     = "C:\Users\tender.GK\Documents\pgsql\data"
$PgLog      = "C:\Users\tender.GK\Documents\pgsql\postgres.log"

$TunnelDir  = "C:\Users\tender.GK\Documents\eis-tunnel\stunnel-msspi\stunnel-msspi"
$TunnelConf = "C:\Users\tender.GK\Documents\eis-tunnel\stunnel.conf"

$BackendDir  = "C:\Users\tender.GK\Documents\tender-aggregator\backend"
$FrontendDir = "C:\Users\tender.GK\Documents\tender-aggregator\frontend"

# Папка с распакованным memurai-developer.portable (внутри должна быть
# подпапка tools\ с memurai.exe) — поправь под то, куда распаковал(а).
$RedisDir  = "C:\Users\tender.GK\Documents\memurai-portable\tools"
$RedisConf = "C:\Users\tender.GK\Documents\memurai-portable\memurai.conf"
# -----------------------------------------------------------------------------

Write-Host "1/7: Postgres..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$PgBin'; .\pg_ctl.exe start -D '$PgData' -l '$PgLog'; Write-Host 'Postgres: см. вывод выше. Окно можно свернуть, но не закрывать.' -ForegroundColor Green"
)
Start-Sleep -Seconds 3

Write-Host "2/7: GOST-TLS туннель (stunnel-msspi)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$TunnelDir'; .\stunnel-msspi.exe '$TunnelConf'"
)
Start-Sleep -Seconds 2

Write-Host "3/7: Redis (Memurai, брокер Celery)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$RedisDir'; .\memurai.exe '$RedisConf'"
)
Start-Sleep -Seconds 2

Write-Host "4/7: Backend (uvicorn)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$BackendDir'; if (Test-Path .venv\Scripts\Activate.ps1) { .venv\Scripts\Activate.ps1 }; alembic upgrade head; if (`$LASTEXITCODE -ne 0) { Write-Host 'Alembic failed; startup stopped.' -ForegroundColor Red; exit `$LASTEXITCODE }; python -m app.seed_sources; if (`$LASTEXITCODE -ne 0) { Write-Host 'Source seeding failed; startup stopped.' -ForegroundColor Red; exit `$LASTEXITCODE }; uvicorn app.main:app --reload"
)
Start-Sleep -Seconds 2

Write-Host "5/7: Celery worker..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$BackendDir'; if (Test-Path .venv\Scripts\Activate.ps1) { .venv\Scripts\Activate.ps1 }; celery -A app.celery_app.celery_app worker --loglevel=INFO --pool=solo"
)
Start-Sleep -Seconds 2

Write-Host "6/7: Celery beat (планировщик — именно он запускает sync_all_task каждые 15 мин)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$BackendDir'; if (Test-Path .venv\Scripts\Activate.ps1) { .venv\Scripts\Activate.ps1 }; celery -A app.celery_app.celery_app beat --loglevel=INFO"
)
Start-Sleep -Seconds 2

Write-Host "7/7: Frontend (vite)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$FrontendDir'; npm run dev"
)

Write-Host ""
Write-Host "Запущено 7 окон. Подожди 5-10 секунд и открой http://localhost:5173" -ForegroundColor Yellow
Write-Host "Проверить, что Celery beat реально начал тикать: в его окне раз в 15 минут" -ForegroundColor Yellow
Write-Host "должна появляться строка про sync_all_task. Если первая проверка нужна сразу," -ForegroundColor Yellow
Write-Host "не жди 15 минут — просто запусти python -m app.sync eis223 вручную, как раньше." -ForegroundColor Yellow
