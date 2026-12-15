"""TETS Portal - BASLAT.bat (ya da paketlenmis TETS-Portal.exe) bu dosyayi calistirir."""
import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False) and sys.stdout is None:
    # Pencereli exe'de konsol yok: hata/uyari mesajlari kullanicinin kendi klasorune yazilsin
    log_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TETS-Portal"
    log_dir.mkdir(parents=True, exist_ok=True)
    sys.stdout = sys.stderr = open(log_dir / "tets_portal.log", "a", encoding="utf-8", buffering=1)

from tets.gui import main  # noqa: E402

if __name__ == "__main__":
    main()
