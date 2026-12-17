@echo off
REM İlan Radar: Ollama + web uygulamasını başlatır ve tarayıcıda açar.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run.ps1" -Open
