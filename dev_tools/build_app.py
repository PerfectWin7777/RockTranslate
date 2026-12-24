"""
RockTranslate — Standalone Application Compilation Script (Web Engine Edition)
Path: dev_tools/build_app.py

This helper script automates the execution of PyInstaller across all platform
targets, bundling all core assets, offline translators, and the headless Chromium
engine into a distribution-ready directory.
Optimized to exclude redundant modules

Usage:
    python dev_tools/build_app.py
"""

import os
import re
import sys
import shutil
import subprocess


def clean_outdated_build_directories(project_root: str) -> None:
    """ Cleans up outdated build and dist_desktop directories before compiling. """
    print("🧹 Cleaning previous compilation cache...")
    for folder in ["build", "dist_desktop"]:  
        path = os.path.join(project_root, folder)
        if os.path.exists(path):
            try:
                shutil.rmtree(path)
                print(f"   -> Removed old directory: {folder}/")
            except OSError as e:
                print(f"   -> Warning: Failed to clean {folder} directory: {e}")

def write_version_file(project_root: str) -> str:
    """
    Writes the Windows version resource of RockTranslate.exe (product name and
    version, shown in the file properties). SignPath checks both before signing.
    """
    init_path = os.path.join(project_root, "src", "rocktranslate", "__init__.py")
    with open(init_path, encoding="utf-8") as f:
        version = re.search(r'__version__\s*=\s*"([^"]+)"', f.read()).group(1)
    numbers = tuple(([int(n) for n in re.findall(r"\d+", version)] + [0] * 4)[:4])
    strings = {
        "CompanyName": "RockTranslate Contributors",
        "FileDescription": "RockTranslate",
        "FileVersion": version,
        "InternalName": "RockTranslate",
        "LegalCopyright": "RockTranslate Contributors, MIT License",
        "OriginalFilename": "RockTranslate.exe",
        "ProductName": "RockTranslate",
        "ProductVersion": version,
    }
    table = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    os.makedirs(os.path.join(project_root, "build"), exist_ok=True)
    path = os.path.join(project_root, "build", "version_info.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(
            f"VSVersionInfo(ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}), "
            f"kids=[StringFileInfo([StringTable('040904B0', [{table}])]), "
            f"VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n"
        )
    return path


def main() -> None:
    """
    Main compilation routine. Resolves system variables, builds arguments,
    and runs PyInstaller to compile the standalone binary.
    """
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if sys.stderr and hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    print("⚙️ Initiating standalone compilation pipeline via PyInstaller...")
    
    # 1. Resolve Project Paths
    dev_tools_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.abspath(os.path.join(dev_tools_dir, ".."))
    
    clean_outdated_build_directories(project_root)

    # 2. Configure PyInstaller Arguments
    entry_point = os.path.join(project_root, "src", "rocktranslate", "web_gui.py")
    if not os.path.exists(entry_point):
        print(f"❌ Error: Entry point web_gui.py not found at: {entry_point}")
        sys.exit(1)

    # Dynamic path data separator (; on Windows, : on Unix)
    path_sep = ";" if os.name == "nt" else ":"
    
    # Include all web asset files (html templates, stylesheets, scripts, splash, etc.)
    # Target path inside _MEIPASS extraction folder matches standard constants layout rules
    assets_src = os.path.abspath(os.path.join(project_root, "src", "rocktranslate", "assets"))
    assets_dest = os.path.join("rocktranslate", "assets")
    
    if not os.path.exists(assets_src):
        print(f"❌ Error: Required assets folder not found at: {assets_src}")
        sys.exit(1)

    # Core PyInstaller execution parameters
    pyinstaller_args = [
        entry_point,
        "--name=RockTranslate",
        "--clean",  # Clears PyInstaller cache
        f"--paths={os.path.join(project_root, 'src')}", 
        "--noconsole",  # Hides the black terminal CMD window on startup
        f"--add-data={assets_src}{path_sep}{assets_dest}",
        # litellm loads parts of itself by name at import time (since 1.114:
        # litellm.rust_bridge.host.model_cost and its native _rust module),
        # which PyInstaller's import scan cannot see: bundle every submodule
        # and binary, or the app reports litellm as missing.
        "--collect-data=litellm",
        "--collect-submodules=litellm",
        "--collect-binaries=litellm",
        "--hidden-import=rocktranslate.selftest",
        "--hidden-import=tiktoken_ext.openai_public",
        "--hidden-import=tiktoken_ext",
        # Webview runtime hidden imports (Critical for Windows .NET & WebKit)
        "--hidden-import=clr",
        "--hidden-import=webview.platforms.winforms",
        "--hidden-import=webview.platforms.cocoa",
        f"--distpath={os.path.join(project_root, 'dist_desktop')}",
    ]

    if os.name == "nt":
        pyinstaller_args.append(f"--version-file={write_version_file(project_root)}")

    # --- ADVANCED SIZE OPTIMIZATION: EXCLUDE UNUSED MODULES ---
    # We explicitly exclude PyQt6, PySide6, and PyMuPDF (fitz) to reduce final binary weight.
    excluded_modules = [
        "PySide6", "shiboken6", "pyside6_essentials", "PySide2",
        "PyQt6", "PyQt5",
        # Exclude PyMuPDF (fitz) to save ~30MB of weight
        "fitz", "pymupdf"
    ]
    for module in excluded_modules:
        pyinstaller_args.append(f"--exclude-module={module}")

    # Discover and apply the application icon dynamically (Windows exe, taskbar, titlebar)
    icon_ico = os.path.join(assets_src, "rocktranslate_icon.ico")
    icon_png = os.path.join(assets_src, "rocktranslate_icon.png")
    icon_path = icon_ico if os.path.exists(icon_ico) else icon_png
    if os.path.exists(icon_path):
        pyinstaller_args.append(f"--icon={icon_path}")
        print(f"🎨 Custom icon discovered and applied: {icon_path}")

    print("🚀 Running PyInstaller command with compiled parameters...")
    
    # Run PyInstaller as a subprocess
    try:
        cmd = [sys.executable, "-m", "PyInstaller"] + pyinstaller_args
        subprocess.run(cmd, check=True, cwd=project_root)
        print("\n🎉 Compilation Succeeded!")
        print(f"📂 Standalone executable is available inside: {os.path.join(project_root, 'dist_desktop', 'RockTranslate')}")
    except FileNotFoundError:
        print(
            "❌ Error: 'pyinstaller' command was not found in this environment.\n"
            "Please ensure you have installed pyinstaller inside your virtual environment:\n"
            "   pip install pyinstaller"
        )
        sys.exit(1)
    except subprocess.CalledProcessError as e:
        print(f"❌ Error: Compilation failed with code {e.returncode}")
        sys.exit(1)


if __name__ == "__main__":
    main()