# -*- mode: python ; coding: utf-8 -*-

import sys
import os
import glob
import re
import sysconfig


def _resolve_app_version() -> str:
    constants_path = os.path.join(os.getcwd(), "src", "constants.py")
    try:
        with open(constants_path, encoding="utf-8") as handle:
            match = re.search(
                r'APP_VERSION\s*=\s*["\']([^"\']+)["\']',
                handle.read(),
            )
    except OSError:
        return "0.0.0"
    return match.group(1) if match else "0.0.0"


APP_VERSION = _resolve_app_version()

# Dynamically locate the DLLs directory from the Python installation
dll_source_dir = os.path.join(sys.base_prefix, 'DLLs')

# Find libssl and libcrypto DLLs
ssl_dlls = glob.glob(os.path.join(dll_source_dir, 'libssl*.dll'))
crypto_dlls = glob.glob(os.path.join(dll_source_dir, 'libcrypto*.dll'))

# Prepare binaries list
my_binaries = []
for dll in ssl_dlls + crypto_dlls:
    my_binaries.append((dll, '.'))

# Ship the licence texts of the bundled Python packages. They live in each
# distribution's metadata, so collecting them at build time keeps the notices
# in sync with the versions actually packaged instead of vendoring copies in
# the repository.
_site_packages = sysconfig.get_paths()['purelib']
_package_licenses = [
    (path, os.path.join('licenses', os.path.basename(os.path.dirname(path))))
    for path in glob.glob(os.path.join(_site_packages, '*.dist-info', 'licenses'))
]

block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=my_binaries,
    datas=[
        ('assets', 'assets'),
        ('src/i18n/catalog', 'src/i18n/catalog'),
        ('.env.sample', '.'),
        ('LICENSE', '.'),
        ('THIRD-PARTY-NOTICES.md', '.'),
        ('src/gui/theme/theme_template.qss', 'src/gui/theme'),
    ] + _package_licenses,
    hiddenimports=['chess', 'PyQt6', 'groq', 'dotenv', 'PyQt6.QtSvg', 'qtawesome', 'packaging', 'packaging.version', 'keyring'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'xmlrpc', 'pydoc', 'pdb'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# Determine executable icon based on platform (Windows requires .ico, macOS converts .png)
exe_icon = 'assets/images/logo.png'
if sys.platform == 'win32':
    ico_path = 'assets/images/logo.ico'
    exe_icon = ico_path if os.path.exists(ico_path) else None

exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name='ChessAnalyzerPro',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=exe_icon,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='ChessAnalyzerPro',
)

app = BUNDLE(
    coll,
    name='ChessAnalyzerPro.app',
    icon='assets/images/logo.png',
    bundle_identifier='com.imutkarsht.chessanalyzerpro',
    info_plist={
        'CFBundleShortVersionString': APP_VERSION,
        'CFBundleVersion': APP_VERSION,
    },
)
