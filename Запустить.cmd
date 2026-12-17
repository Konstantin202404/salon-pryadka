@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Салон "Прядка": http://127.0.0.1:8797   (админка /admin, пароль ADMIN_PASSWORD, по умолчанию salon-admin)
echo Напоминания: SMS/ВК; без ключей провайдеров — учебный outbox (runtime/outbox).
echo Остановка: Ctrl+C в этом окне.
python server.py
pause
