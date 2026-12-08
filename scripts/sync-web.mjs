import { copyFile, mkdir } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const web = resolve(root, "web");
const destination = resolve(root, "www");

await mkdir(destination, { recursive: true });
for (const file of ["index.html", "clinic-pro-icon.svg", "manifest.webmanifest"]) {
  await copyFile(resolve(web, file), resolve(destination, file));
}
console.log("Clinic Pro web interface, app icon and manifest copied to www/");
