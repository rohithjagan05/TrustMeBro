@echo off
rem NBA Edge logger wrapper for Windows Task Scheduler (Phase 1).
rem Usage: run_logger.cmd pick   or   run_logger.cmd settle
cd /d "%~dp0.."
if not exist data\logs mkdir data\logs
echo ==== %DATE% %TIME% %1 ==== >> data\logs\%1.log
".venv\Scripts\python.exe" -m nba_edge.logger %1 >> data\logs\%1.log 2>&1
