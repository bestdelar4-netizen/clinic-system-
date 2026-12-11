import { openClinicDatabase } from "./local-database.js";

const FORMAT = "CLINICPRO-BACKUP";
const VERSION = 1;
const ITERATIONS = 310000;
const TABLES = [
  "clinics", "users", "patients", "appointments", "visits",
  "invoices", "invoice_items", "payments", "licenses", "audit_logs"
];
const DELETE_ORDER = [...TABLES].filter(table => table !== "clinics").reverse();
const encoder = new TextEncoder();
const decoder = new TextDecoder();

function toBase64(bytes) {
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}
function fromBase64(value) {
  if (typeof value !== "string" || value.length > 80_000_000) throw new Error("ملف النسخة غير صالح أو حجمه أكبر من المسموح.");
  const binary = atob(value);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
}
async function deriveKey(passphrase, salt) {
  const material = await crypto.subtle.importKey("raw", encoder.encode(passphrase), "PBKDF2", false, ["deriveKey"]);
  return crypto.subtle.deriveKey(
    { name: "PBKDF2", salt, iterations: ITERATIONS, hash: "SHA-256" },
    material, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]
  );
}
function validatePassphrase(value) {
  if (typeof value !== "string" || value.length < 12 || value.length > 256) {
    throw new Error("كلمة مرور النسخة يجب أن تكون من 12 إلى 256 حرفاً.");
  }
  return value;
}
function validatePayload(payload, clinicId) {
  if (!payload || payload.format !== FORMAT || payload.version !== VERSION ||
      !Number.isInteger(payload.clinicId) || payload.clinicId !== clinicId ||
      !payload.tables || typeof payload.tables !== "object") {
    throw new Error("محتوى النسخة غير صالح أو لا يخص هذه العيادة.");
  }
  for (const table of TABLES) {
    const records = payload.tables[table];
    if (!Array.isArray(records) || records.length > 1_000_000) throw new Error("بيانات النسخة غير مكتملة: " + table);
    for (const row of records) {
      if (!row || typeof row !== "object" || Array.isArray(row) ||
          (table === "clinics" ? Number(row.id) !== clinicId : Number(row.clinic_id) !== clinicId)) throw new Error("تحتوي النسخة على سجل غير صالح أو تابع لعيادة أخرى.");
    }
  }
  if (payload.tables.clinics.length !== 1 || Number(payload.tables.clinics[0].id) !== clinicId) {
    throw new Error("ملف النسخة لا يحتوي على بيانات العيادة الصحيحة.");
  }
}
export async function createEncryptedBackup(clinicId, passphrase, database = null) {
  validatePassphrase(passphrase);
  const db = database || await openClinicDatabase();
  const tables = {};
  for (const table of TABLES) {
    const result = table === "clinics"
      ? await db.query("SELECT * FROM clinics WHERE id = ?", [clinicId])
      : await db.query(`SELECT * FROM ${table} WHERE clinic_id = ?`, [clinicId]);
    tables[table] = result.values || [];
  }
  const payload = { format: FORMAT, version: VERSION, clinicId, createdAt: new Date().toISOString(), tables };
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const key = await deriveKey(passphrase, salt);
  const plaintext = encoder.encode(JSON.stringify(payload));
  const ciphertext = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, plaintext);
  return JSON.stringify({
    format: FORMAT, version: VERSION, kdf: "PBKDF2-SHA256", iterations: ITERATIONS,
    cipher: "AES-256-GCM", salt: toBase64(salt), iv: toBase64(iv),
    ciphertext: toBase64(new Uint8Array(ciphertext))
  });
}
export async function restoreEncryptedBackup(clinicId, passphrase, serialized, database = null) {
  validatePassphrase(passphrase);
  if (typeof serialized !== "string" || serialized.length > 80_000_000) throw new Error("حجم ملف النسخة غير مقبول.");
  let envelope;
  try { envelope = JSON.parse(serialized); } catch { throw new Error("ملف النسخة ليس ملف Clinic Pro صالحاً."); }
  if (envelope?.format !== FORMAT || envelope.version !== VERSION ||
      envelope.kdf !== "PBKDF2-SHA256" || envelope.iterations !== ITERATIONS ||
      envelope.cipher !== "AES-256-GCM") throw new Error("إصدار أو تنسيق النسخة غير مدعوم.");
  let plaintext;
  try {
    const key = await deriveKey(passphrase, fromBase64(envelope.salt));
    plaintext = await crypto.subtle.decrypt(
      { name: "AES-GCM", iv: fromBase64(envelope.iv) }, key, fromBase64(envelope.ciphertext)
    );
  } catch {
    throw new Error("تعذر فك النسخة. تأكد من كلمة المرور وأن الملف لم يتم تعديله.");
  }
  let payload;
  try { payload = JSON.parse(decoder.decode(plaintext)); } catch { throw new Error("محتوى النسخة بعد فك التشفير تالف."); }
  validatePayload(payload, clinicId);

  const db = database || await openClinicDatabase();
  const currentClinic = await db.query("SELECT id FROM clinics WHERE id = ? LIMIT 1", [clinicId]);
  if (!currentClinic.values?.length) throw new Error("العيادة الحالية غير موجودة؛ أوقفنا الاستعادة لحماية البيانات.");

  let began = false;
  try {
    await db.execute("PRAGMA foreign_keys = OFF");
    await db.execute("BEGIN IMMEDIATE");
    began = true;
    for (const table of DELETE_ORDER) await db.run(`DELETE FROM ${table} WHERE clinic_id = ?`, [clinicId]);
    for (const table of TABLES.filter(name => name !== "clinics")) {
      const records = payload.tables[table];
      for (const row of records) {
        const columns = Object.keys(row);
        if (!columns.length || columns.some(column => !/^[a-z_][a-z0-9_]*$/i.test(column))) {
          throw new Error("أسماء أعمدة غير صالحة في النسخة.");
        }
        const sql = `INSERT INTO ${table} (${columns.join(",")}) VALUES (${columns.map(() => "?").join(",")})`;
        await db.run(sql, columns.map(column => row[column] ?? null));
      }
    }
    await db.execute("COMMIT");
    began = false;
  } catch (error) {
    if (began) {
      try { await db.execute("ROLLBACK"); } catch {}
    }
    throw new Error("فشلت الاستعادة وتم التراجع عن التغييرات: " + (error?.message || "خطأ غير معروف"));
  } finally {
    try { await db.execute("PRAGMA foreign_keys = ON"); } catch {}
  }
  return { restored: true, records: TABLES.reduce((sum, table) => sum + payload.tables[table].length, 0) };
}
