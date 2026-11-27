@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYCMD=python"
where py >nul 2>nul
if %errorlevel%==0 set "PYCMD=py -3"

if exist "jp_mod.awypatch" (
    %PYCMD% scripts\apply_jp_mod.py %1
) else if exist "dist\jp_mod.awypatch" (
    %PYCMD% scripts\apply_jp_mod.py %1 dist\jp_mod.awypatch
) else (
    %PYCMD% scripts\build_jp_mod.py %*
)
pause
