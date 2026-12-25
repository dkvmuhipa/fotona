import re
from pathlib import PurePosixPath


def _stem(filename: str) -> str:
    return PurePosixPath(filename).stem


def _safe_bat(text: str) -> str:
    return re.sub(r'[&|<>^%"!\r\n`]', "", text)


def _safe_shell(text: str) -> str:
    return re.sub(r'["\'`$\\\r\n]', "", text)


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
    safe_title = _safe_bat(gallery_title)
    lines = [
        "@echo off",
        "setlocal enabledelayedexpansion",
        f'echo ======================================================',
        f'echo  FOTONA - Sortir File Master ({safe_title})',
        f'echo  Total file terpilih: {len(filenames)}',
        f'echo ======================================================',
        'if not exist "SELECTED" mkdir "SELECTED"',
        "set COUNT=0",
        "",
    ]
    for fname in filenames:
        stem = _safe_bat(_stem(fname))
        if not stem:
            continue
        lines.append(f'for /r %%F in ("{stem}.*") do (')
        lines.append('    echo %%~dpF | findstr /i "\\SELECTED\\" >nul')
        lines.append('    if errorlevel 1 (')
        lines.append('        copy /y "%%F" "SELECTED\\" >nul')
        lines.append('        echo [OK] %%~nxF')
        lines.append('        set /a COUNT+=1')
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
    safe_title = _safe_shell(gallery_title)
    lines = [
        "#!/bin/bash",
        'cd "$(dirname "$0")"',
        'echo "======================================================"',
        f'echo " FOTONA - Sortir File Master ({safe_title})"',
        f'echo " Total file terpilih: {len(filenames)}"',
        'echo "======================================================"',
        'mkdir -p "SELECTED"',
        "COUNT=0",
        "",
    ]
    for fname in filenames:
        stem = _safe_shell(_stem(fname))
        if not stem:
            continue
        lines.append(f'while IFS= read -r -d "" f; do')
        lines.append('  cp -f "$f" "SELECTED/"')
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
