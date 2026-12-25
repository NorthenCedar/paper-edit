$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$env:TEMP=$env:TMP="$PSScriptRoot\tmp"
$env:PYINSTALLER_CONFIG_DIR="$PSScriptRoot\.cache\pack"
$env:PYTHONUTF8='1'
& .\.venv\Scripts\python.exe -m PyInstaller --windowed --onedir --name PaperEdit --icon paper.ico --collect-data rapidocr_onnxruntime --collect-binaries pymupdf --collect-binaries onnxruntime --hidden-import fontTools.subset --hidden-import fontTools.agl --hidden-import fontTools.ttLib --hidden-import glyph_cutout --hidden-import scan_blend --hidden-import stamps --hidden-import ui_polish --hidden-import annotations --add-data "练习册.pdf:." --add-data "表格练习.pdf:." --add-data "paper.png:." --add-data "bundled_fonts:bundled_fonts" --add-data "models/lama_fp32.onnx:models" --workpath tmp/build --distpath stage app.py > tmp\build.log 2>&1
Get-Content tmp\build.log -Tail 12
exit $LASTEXITCODE