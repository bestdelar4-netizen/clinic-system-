from pathlib import Path
import argparse
import cairosvg
from PIL import Image
from io import BytesIO

ROOT = Path(__file__).resolve().parents[1]
SVG = ROOT / "assets" / "clinic-pro-icon.svg"
parser = argparse.ArgumentParser()
parser.add_argument("--android", action="store_true")
parser.add_argument("--windows", action="store_true")
args = parser.parse_args()
png = cairosvg.svg2png(url=str(SVG), output_width=1024, output_height=1024)
im = Image.open(BytesIO(png)).convert("RGBA")
if args.android:
    base = ROOT / "android" / "app" / "src" / "main" / "res"
    sizes = {"mdpi":48, "hdpi":72, "xhdpi":96, "xxhdpi":144, "xxxhdpi":192}
    for density, size in sizes.items():
        folder = base / f"mipmap-{density}"
        folder.mkdir(parents=True, exist_ok=True)
        icon = im.resize((size,size), Image.Resampling.LANCZOS)
        icon.save(folder / "ic_launcher.png", optimize=True)
        icon.save(folder / "ic_launcher_round.png", optimize=True)
    manifest = ROOT / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
    text = manifest.read_text(encoding="utf-8")
    import re
    text = re.sub(r'android:icon="[^"]*"', 'android:icon="@mipmap/ic_launcher"', text)
    text = re.sub(r'android:roundIcon="[^"]*"', 'android:roundIcon="@mipmap/ic_launcher_round"', text)
    if 'android:roundIcon=' not in text:
        text = text.replace('android:icon="@mipmap/ic_launcher"', 'android:icon="@mipmap/ic_launcher" android:roundIcon="@mipmap/ic_launcher_round"')
    manifest.write_text(text, encoding="utf-8")
if args.windows:
    (ROOT / "assets").mkdir(exist_ok=True)
    im.save(ROOT / "assets" / "clinic-pro-icon.ico", format="ICO", sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
print("Clinic Pro icons generated.")
