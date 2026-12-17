@echo off
setlocal
cd /d "%~dp0"
if not defined BUILD_PYTHON set "BUILD_PYTHON=python"
"%BUILD_PYTHON%" -B -m unittest discover -q
if errorlevel 1 exit /b 1
"%BUILD_PYTHON%" build.py
if errorlevel 1 exit /b 1
echo Built dist\PalworldGuildRepair.exe
