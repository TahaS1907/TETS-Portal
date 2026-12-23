# PyInstaller paket tarifi: PAKETLE.bat bunu kullanir.
#   .venv\Scripts\python.exe -m PyInstaller --noconfirm --clean TETS-Portal.spec
# Cikti: dist\TETS-Portal\TETS-Portal.exe (+ _internal klasoru). Klasorun tamami birlikte tasinir.
import importlib.util

from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [
    ("tets/sources/qlik_engine.js", "tets/sources"),
    ("tets/sources/qlik_screen.js", "tets/sources"),
    ("tets/sources/qlik_listbox.js", "tets/sources"),
    ("anlasma_arama/kategoriler.json", "anlasma_arama"),
    ("anlasma_arama/es_anlamlilar.json", "anlasma_arama"),
    ("config.ornek.yaml", "."),
]
binaries = []
hiddenimports = [
    "tets.gui", "tets.anlasma_tab", "tets.pmp_tab", "tets.pmp", "tets.pn_arama_tab", "tets.pn_arama", "tets.eo_arama_tab", "tets.eo_arama", "tets.envanter", "tets.envanter_arama",
    "tets.sources.qlik_source", "tets.sources.excel_source", "tets.fa.runner", "tets.fa.report",
    "anlasma_arama.engine", "anlasma_arama.extract", "anlasma_arama.normalize", "anlasma_arama.sections",
    "anlasma_arama.categorize", "pypdf", "pdfplumber", "docx", "openpyxl", "yaml",
]

# Playwright surucusu (tarayiciyi yoneten kucuk program) pakete girmeli; tarayici olarak Edge kullanilir.
for pkg in ("playwright",):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

# Istege bagli: Windows OCR (winrt), PDF goruntuleme (pypdfium2), eski .doc icin Word (pywin32)
for opt in ("winrt", "pypdfium2"):
    if importlib.util.find_spec(opt):
        d, b, h = collect_all(opt)
        datas += d
        binaries += b
        hiddenimports += h
for opt in ("win32com", "pythoncom"):
    if importlib.util.find_spec(opt):
        hiddenimports += collect_submodules(opt)

a = Analysis(
    ["portal_giris.py"],
    pathex=["."],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["pytest", "reportlab", "flask", "anlasma_arama.web", "tests"],
    noarchive=False,
)
pyz = PYZ(a.pure)
import os

icon = "assets/logo.ico" if os.path.exists("assets/logo.ico") else None   # istege bagli simge
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="TETS-Portal", console=False, icon=icon)
coll = COLLECT(exe, a.binaries, a.datas, name="TETS-Portal")
