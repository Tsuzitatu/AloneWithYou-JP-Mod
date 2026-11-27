@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 scripts\restore_vanilla.py %1
) else (
    python scripts\restore_vanilla.py %1
)
pause
