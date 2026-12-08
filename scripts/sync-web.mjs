import { copyFile, mkdir } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const source = resolve(root, "web/index.html");
const destination = resolve(root, "www/index.html");

await mkdir(dirname(destination), { recursive: true });
await copyFile(source, destination);
console.log("Clinic Pro web interface copied to www/index.html");
