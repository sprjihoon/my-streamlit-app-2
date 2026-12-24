@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo 단건 역발행 프로그램 빌드
python -m pip install -r requirements.txt
python -m PyInstaller build.spec --clean --noconfirm
echo 결과: dist\TillionReverse.exe
pause
