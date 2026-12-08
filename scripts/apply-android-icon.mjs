import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const source = resolve(root, "assets/android");
const androidMain = resolve(root, "android/app/src/main");
const manifestPath = resolve(androidMain, "AndroidManifest.xml");

try {
  await readFile(manifestPath, "utf8");
} catch {
  console.error("Android project not found. Run: npx cap add android");
  process.exit(1);
}

const resources = [
  ["clinic_pro_icon_foreground.xml", "res/drawable/clinic_pro_icon_foreground.xml"],
  ["ic_launcher.xml", "res/mipmap-anydpi/ic_launcher.xml"],
  ["ic_launcher.xml", "res/mipmap-anydpi/ic_launcher_round.xml"],
  ["ic_launcher_adaptive.xml", "res/mipmap-anydpi-v26/ic_launcher.xml"],
  ["ic_launcher_adaptive.xml", "res/mipmap-anydpi-v26/ic_launcher_round.xml"],
  ["clinic_pro_icon_colors.xml", "res/values/clinic_pro_icon_colors.xml"]
];

for (const [from, to] of resources) {
  const destination = resolve(androidMain, to);
  await mkdir(dirname(destination), { recursive: true });
  await copyFile(resolve(source, from), destination);
}

let manifest = await readFile(manifestPath, "utf8");
if (/android:icon="[^"]*"/.test(manifest)) {
  manifest = manifest.replace(/android:icon="[^"]*"/, 'android:icon="@mipmap/ic_launcher"');
} else {
  manifest = manifest.replace("<application", '<application android:icon="@mipmap/ic_launcher"');
}
if (/android:roundIcon="[^"]*"/.test(manifest)) {
  manifest = manifest.replace(/android:roundIcon="[^"]*"/, 'android:roundIcon="@mipmap/ic_launcher_round"');
} else {
  manifest = manifest.replace('android:icon="@mipmap/ic_launcher"', 'android:icon="@mipmap/ic_launcher" android:roundIcon="@mipmap/ic_launcher_round"');
}
await writeFile(manifestPath, manifest, "utf8");
console.log("Clinic Pro native Android launcher icons applied.");
