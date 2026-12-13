from pathlib import Path
import argparse
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--android", action="store_true")
parser.add_argument("--windows", action="store_true")
args = parser.parse_args()

S = 1024
im = Image.new("RGBA", (S, S), (2, 12, 34, 255))
px = im.load()
for y in range(S):
    for x in range(S):
        t = y / S
        glow = max(0, 1 - (((x-510)**2 + (y-330)**2)**0.5)/760)
        px[x,y] = (int(2+5*glow), int(12+28*glow), int(35+105*glow*(1-t*.45)), 255)
d = ImageDraw.Draw(im)
d.rounded_rectangle((12,12,1012,1012), radius=185, outline=(18,205,255), width=18)
# Medical cross
d.rounded_rectangle((390,65,635,820), radius=85, fill=(5,111,224), outline=(245,252,255), width=18)
d.rounded_rectangle((120,320,900,575), radius=85, fill=(5,111,224), outline=(245,252,255), width=18)
# pulse line
pulse=[(95,455),(275,455),(330,405),(385,515),(470,235),(555,645),(635,420),(690,490),(755,455),(925,455)]
d.line(pulse, fill=(70,245,255), width=20, joint="curve")
# stethoscope arc and earpieces
d.arc((230,105,680,650), 15, 170, fill=(250,253,255), width=28)
d.line((250,220,300,390,385,485,500,510), fill=(250,253,255), width=30)
d.rounded_rectangle((205,95,310,160), radius=28, fill=(250,253,255))
d.rounded_rectangle((595,100,700,165), radius=28, fill=(250,253,255))
d.ellipse((680,535,865,720), fill=(5,24,55), outline=(250,253,255), width=24)
d.ellipse((720,575,825,680), outline=(110,225,255), width=14)
d.ellipse((760,615,785,640), fill=(250,253,255))
# brand title
try:
    bold=ImageFont.truetype("arialbd.ttf", 100)
    regular=ImageFont.truetype("arial.ttf", 32)
except OSError:
    bold=ImageFont.load_default()
    regular=ImageFont.load_default()
d.rounded_rectangle((95,790,930,925), radius=42, fill=(2,15,38,235), outline=(20,190,240), width=5)
d.text((512,810),"Clinic Pro",font=bold,fill=(245,250,255),anchor="mt",stroke_width=1)
d.text((512,920),"ENG-SEIF MOHAMED  •  ENG-MAHMOUD ALAA",font=regular,fill=(70,230,250),anchor="ms")
icon=im.resize((512,512),Image.Resampling.LANCZOS)
if args.android:
    base=ROOT/"android"/"app"/"src"/"main"/"res"
    for density,size in {"mdpi":48,"hdpi":72,"xhdpi":96,"xxhdpi":144,"xxxhdpi":192}.items():
        folder=base/f"mipmap-{density}"
        folder.mkdir(parents=True,exist_ok=True)
        icon.resize((size,size),Image.Resampling.LANCZOS).save(folder/"ic_launcher.png")
        icon.resize((size,size),Image.Resampling.LANCZOS).save(folder/"ic_launcher_round.png")
    manifest=ROOT/"android"/"app"/"src"/"main"/"AndroidManifest.xml"
    import re
    text=manifest.read_text(encoding="utf-8")
    text=re.sub(r'android:icon="[^"]*"','android:icon="@mipmap/ic_launcher"',text)
    text=re.sub(r'android:roundIcon="[^"]*"','android:roundIcon="@mipmap/ic_launcher_round"',text)
    if 'android:roundIcon=' not in text:
        text=text.replace('android:icon="@mipmap/ic_launcher"','android:icon="@mipmap/ic_launcher" android:roundIcon="@mipmap/ic_launcher_round"')
    manifest.write_text(text,encoding="utf-8")
if args.windows:
    (ROOT/"assets").mkdir(exist_ok=True)
    im.save(ROOT/"assets"/"clinic-pro-icon.ico",format="ICO",sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
print("Clinic Pro icons generated with Pillow.")
