@echo off
rem Copyright (C) 2026 Yu Junzhan
rem SPDX-License-Identifier: AGPL-3.0-only
rem Additional attribution term under AGPL-3.0 section 7(b): see NOTICE.
cd /d "%~dp0"
python -m PyInstaller --noconfirm --clean --onedir --console --noupx --name Shiguang --add-data "index.html:." --collect-all rapidocr_onnxruntime --collect-all pypdfium2_raw --collect-all onnxruntime --collect-all reportlab launch.py
