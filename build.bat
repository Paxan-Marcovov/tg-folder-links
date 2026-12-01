@echo off
rem Сборка TG Folder Links.exe (одним файлом). Нужен Python 3.11+.
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt pyinstaller
.venv\Scripts\pyinstaller --noconfirm --onefile --windowed --name "TG Folder Links" --icon icon.ico --add-data "icon.ico;." tg_folder_links.py
echo.
echo Готово: dist\TG Folder Links.exe
pause
