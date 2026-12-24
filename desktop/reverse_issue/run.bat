@echo off
chcp 65001 > nul
cd /d "%~dp0\..\.."
python -m desktop.reverse_issue.main
pause
