"""Static checks for the 7941W Badge Cloner build artifacts (no hardware required)."""
from pathlib import Path
import hashlib
import re

root = Path(__file__).resolve().parents[1]
source = (root / "src" / "main.cpp").read_text(encoding="utf-8")

m = re.search(r'#define APP_VERSION "([0-9.]+)"', source)
assert m, "APP_VERSION not found"
version = m.group(1)

assert 'M5Cardputer.Display.setRotation(0);' in source, "landscape rotation 0 required"
assert 'CMD_READ_ID 0x15' in source, "missing 0x15 read-ID command"
assert 'CMD_WRITE_T5577 0x16' in source, "missing 0x16 write-T5577 command"
assert '0xAB' in source and '0xBA' in source, "missing send header"
assert '0xCD' in source and '0xDC' in source, "missing receive header"

build = root / ".pio" / "build" / "cardputer_adv"
merged_path = root / "dist" / f"Cardputer_7941W_Cloner_v{version}.bin"
app_path = root / "dist" / f"Cardputer_7941W_Cloner_v{version}_M5Launcher.bin"
merged = merged_path.read_bytes()
app = app_path.read_bytes()

boot_app0 = Path.home() / ".platformio" / "packages" / "framework-arduinoespressif32" / "tools" / "partitions" / "boot_app0.bin"
components = [
    (0xE000, boot_app0),
    (0x8000, build / "partitions.bin"),
    (0x10000, build / "firmware.bin"),
]
for offset, path in components:
    data = path.read_bytes()
    assert merged[offset:offset + len(data)] == data, f"mismatch at {offset:#x}: {path}"

assert merged[0] == 0xE9, "missing bootloader at 0x0"
assert merged[0x8000] == 0xAA, "missing partition table at 0x8000"
assert merged[0x10000] == 0xE9, "missing app image at 0x10000"
assert app == (build / "firmware.bin").read_bytes(), "M5Launcher bin differs from app"
assert merged[0x10000:0x10000 + len(app)] == app, "app mismatch inside merged image"

print(f"APP_VERSION: {version}")
print(f"Merged image: {len(merged)} bytes")
print(f"M5Launcher image: {len(app)} bytes")
print(f"Merged SHA256: {hashlib.sha256(merged).hexdigest()}")
print(f"M5Launcher SHA256: {hashlib.sha256(app).hexdigest()}")
print("All checks passed")