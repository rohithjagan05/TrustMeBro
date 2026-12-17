@echo off
rem NBA Edge local app (FR-17): opens http://127.0.0.1:8765/ in your browser. Close this window to stop it.
cd /d "%~dp0.."
".venv\Scripts\python.exe" -m nba_edge.ui %*
