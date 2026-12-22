import re
from pathlib import PurePosixPath

_SAFE_STEM_RE = re.compile(r"[^a-zA-Z0-9._() -]+")
_UNSAFE_TITLE_RE = re.compile(r'[\r\n&|<>^%!"\'`$\\;]+')


def _stem(filename: str) -> str:
    return PurePosixPath(filename).stem


def _safe_stem(filename: str) -> str:
    """Bersihkan nama file dari karakter metakarakter shell/batch untuk mencegah command injection."""
    raw = _stem(filename)
    cleaned = _SAFE_STEM_RE.sub("", raw).strip(" .")
    return cleaned


def _safe_title(title: str) -> str:
    """Bersihkan judul galeri dari metakarakter shell/batch."""
    return _UNSAFE_TITLE_RE.sub("", (title or "")).strip()[:120]


def build_lightroom_query(filenames: list[str]) -> str:
    """Query filter untuk Lightroom Classic (Library Filter -> Text -> Filename -> Contains)."""
    stems = [_stem(f) for f in filenames]
    return " ".join(stems)


def build_lightroom_or_query(filenames: list[str]) -> str:
    """Format OR query alternatif untuk Lightroom / Bridge."""
    stems = [_stem(f) for f in filenames]
    return " OR ".join(stems)


def build_capture_one_query(filenames: list[str]) -> str:
    """Daftar nama file dipisahkan koma untuk Select By Filename List di Capture One."""
    return ", ".join(_stem(f) for f in filenames)


def build_windows_bat_script(gallery_title: str, filenames: list[str]) -> str:
    """Skrip Windows (.bat) untuk menyalin file JPG & RAW terpilih ke folder SELECTED."""
    safe_title = _safe_title(gallery_title)
    safe_stems = [s for f in filenames if (s := _safe_stem(f))]
    lines = [
        "@echo off",
        "setlocal enabledelayedexpansion",
        'echo ======================================================',
        f"echo  FOTONA - Sortir File Master ({safe_title})",
        f"echo  Total file terpilih: {len(safe_stems)}",
        'echo ======================================================',
        'if not exist "SELECTED" mkdir "SELECTED"',
        "set COUNT=0",
        "",
    ]
    for stem in safe_stems:
        lines.append(f'for /r %%F in ("{stem}.*") do (')
        lines.append('    echo %%~dpF | findstr /i "\\SELECTED\\" >nul')
        lines.append("    if errorlevel 1 (")
        lines.append('        copy /y "%%F" "SELECTED\\" >nul')
        lines.append("        echo [OK] %%~nxF")
        lines.append("        set /a COUNT+=1")
        lines.append("    )")
        lines.append(")")
    lines.extend(
        [
            "",
            'echo ------------------------------------------------------',
            'echo Selesai! Total !COUNT! file master berhasil disalin ke folder SELECTED.',
            "pause",
        ]
    )
    return "\r\n".join(lines) + "\r\n"


def build_unix_command_script(gallery_title: str, filenames: list[str]) -> str:
    """Skrip macOS/Linux (.command / .sh) untuk menyalin file JPG & RAW terpilih ke folder SELECTED."""
    safe_title = _safe_title(gallery_title)
    safe_stems = [s for f in filenames if (s := _safe_stem(f))]
    lines = [
        "#!/bin/bash",
        'cd "$(dirname "$0")" || exit 1',
        'echo "======================================================"',
        f'echo " FOTONA - Sortir File Master ({safe_title})"',
        f'echo " Total file terpilih: {len(safe_stems)}"',
        'echo "======================================================"',
        'mkdir -p "SELECTED"',
        "COUNT=0",
        "",
    ]
    for stem in safe_stems:
        lines.append('while IFS= read -r -d "" f; do')
        lines.append('  cp -f -- "$f" "SELECTED/"')
        lines.append('  echo "[OK] $(basename "$f")"')
        lines.append("  COUNT=$((COUNT + 1))")
        lines.append(f'done < <(find . -path "./SELECTED" -prune -o -type f -iname "{stem}.*" -print0)')
    lines.extend(
        [
            "",
            'echo "------------------------------------------------------"',
            'echo "Selesai! Total $COUNT file master berhasil disalin ke folder SELECTED."',
        ]
    )
    return "\n".join(lines) + "\n"
