import { openClinicDatabase } from "./local-database.js";

const ITERATIONS = 310000;
const encoder = new TextEncoder();
let activeSession = null;

function bytesToBase64(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

function base64ToBytes(value) {
  const binary = atob(value);
  return Uint8Array.from(binary, character => character.charCodeAt(0));
}

function validatePassword(password) {
  if (typeof password !== "string" || password.length < 12 || password.length > 256) {
    throw new Error("كلمة المرور يجب ألا تقل عن 12 حرفاً.");
  }
}

async function derivePassword(password, salt, iterations = ITERATIONS) {
  if (!globalThis.crypto?.subtle) {
    throw new Error("ميزة التشفير الآمن غير متاحة على هذا الجهاز.");
  }
  const material = await crypto.subtle.importKey(
    "raw",
    encoder.encode(password),
    "PBKDF2",
    false,
    ["deriveBits"]
  );
  return new Uint8Array(await crypto.subtle.deriveBits(
    { name: "PBKDF2", salt, iterations, hash: "SHA-256" },
    material,
    256
  ));
}

async function hashPassword(password) {
  validatePassword(password);
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const derived = await derivePassword(password, salt);
  return `pbkdf2-sha256$${ITERATIONS}$${bytesToBase64(salt)}$${bytesToBase64(derived)}`;
}

async function verifyPassword(password, encoded) {
  if (typeof encoded !== "string") return false;
  const [scheme, rounds, saltText, hashText] = encoded.split("$");
  const iterations = Number(rounds);
  if (scheme !== "pbkdf2-sha256" || !Number.isInteger(iterations) ||
      iterations < 100000 || iterations > 1000000 || !saltText || !hashText) {
    return false;
  }
  try {
    const expected = base64ToBytes(hashText);
    const actual = await derivePassword(password, base64ToBytes(saltText), iterations);
    if (actual.length !== expected.length) return false;
    let difference = 0;
    for (let index = 0; index < actual.length; index += 1) {
      difference |= actual[index] ^ expected[index];
    }
    return difference === 0;
  } catch {
    return false;
  }
}

function insertedId(result) {
  return result?.changes?.lastId ?? result?.lastId ?? result?.changes?.insertId ?? null;
}

export async function hasInitialSetup() {
  const db = await openClinicDatabase();
  const result = await db.query("SELECT COUNT(*) AS total FROM clinics");
  return Number(result.values?.[0]?.total || 0) > 0;
}

export async function createInitialClinic(input) {
  const clinicName = String(input?.clinic_name || "").trim();
  const displayName = String(input?.display_name || "").trim();
  const username = String(input?.username || "").trim().toLowerCase();
  const password = String(input?.password || "");

  if (clinicName.length < 2 || clinicName.length > 160) {
    throw new Error("اكتب اسم العيادة بشكل صحيح.");
  }
  if (displayName.length < 2 || displayName.length > 120) {
    throw new Error("اكتب اسم مدير العيادة بشكل صحيح.");
  }
  if (!/^[a-zA-Z0-9_.-]{3,40}$/.test(username)) {
    throw new Error("اسم المستخدم يجب أن يكون 3 إلى 40 حرفاً إنجليزياً أو رقماً.");
  }

  const passwordHash = await hashPassword(password);
  const timestamp = new Date().toISOString();
  const db = await openClinicDatabase();

  // Capacitor SQLite's run() already wraps each statement in its own
  // transaction. Starting a manual transaction here causes
  // "beginTransactionAlready in transaction" on Android.
  // Keep each write self-contained and compensate if setup stops midway.
  let clinicId = null;
  try {
    const existing = await db.query("SELECT id FROM clinics LIMIT 1");
    if (existing.values?.length) {
      throw new Error("تم إعداد هذه العيادة بالفعل. سجل الدخول بدلاً من إنشاء مدير جديد.");
    }

    const clinicResult = await db.run(
      "INSERT INTO clinics (name, active, created_at) VALUES (?, 1, ?)",
      [clinicName, timestamp]
    );
    clinicId = insertedId(clinicResult);
    if (!clinicId) throw new Error("تعذر إنشاء سجل العيادة.");

    const userResult = await db.run(
      `INSERT INTO users
       (clinic_id, username, password_hash, role, display_name, active, created_at)
       VALUES (?, ?, ?, 'clinic_admin', ?, 1, ?)`,
      [clinicId, username, passwordHash, displayName, timestamp]
    );
    const userId = insertedId(userResult);
    if (!userId) throw new Error("تعذر إنشاء حساب مدير العيادة.");

    const trialExpiresAt = new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString();
    const trialFeatures = ["patients", "appointments", "visits", "invoices", "reports", "staff"];
    await db.run(
      `INSERT INTO licenses
       (clinic_id, license_code_hash, status, expires_at, activated_at, license_payload)
       VALUES (?, '', 'active', ?, ?, ?)`,
      [clinicId, trialExpiresAt, timestamp, JSON.stringify({ plan: 'trial', features: trialFeatures })]
    );

    activeSession = { clinicId: Number(clinicId), userId: Number(userId), role: "clinic_admin" };
    return {
      clinic: { id: Number(clinicId), name: clinicName },
      user: { id: Number(userId), username, display_name: displayName, role: "clinic_admin" }
    };
  } catch (error) {
    if (clinicId) {
      try {
        await db.run("DELETE FROM licenses WHERE clinic_id = ?", [clinicId]);
        await db.run("DELETE FROM users WHERE clinic_id = ?", [clinicId]);
        await db.run("DELETE FROM clinics WHERE id = ?", [clinicId]);
      } catch (cleanupError) {
        console.error("Clinic setup cleanup failed:", cleanupError);
      }
    }
    throw error;
  }
}

export async function loginLocal(usernameInput, passwordInput) {
  const username = String(usernameInput || "").trim().toLowerCase();
  const password = String(passwordInput || "");
  if (!username || !password) throw new Error("اكتب اسم المستخدم وكلمة المرور.");

  const db = await openClinicDatabase();
  const result = await db.query(
    `SELECT u.id, u.clinic_id, u.username, u.password_hash, u.role,
            u.display_name, u.active, c.name AS clinic_name, c.active AS clinic_active
     FROM users u
     JOIN clinics c ON c.id = u.clinic_id
     WHERE u.username = ?
     LIMIT 1`,
    [username]
  );
  const user = result.values?.[0];
  if (!user || !user.active || !user.clinic_active ||
      !(await verifyPassword(password, user.password_hash))) {
    throw new Error("اسم المستخدم أو كلمة المرور غير صحيحة أو الحساب موقوف.");
  }

  activeSession = {
    clinicId: Number(user.clinic_id),
    userId: Number(user.id),
    role: user.role
  };
  return {
    clinic: { id: Number(user.clinic_id), name: user.clinic_name },
    user: {
      id: Number(user.id),
      username: user.username,
      display_name: user.display_name,
      role: user.role
    }
  };
}

export function getLocalSession() {
  return activeSession ? { ...activeSession } : null;
}

export function logoutLocal() {
  activeSession = null;
}

export async function listLocalUsers() {
  if (!activeSession || activeSession.role !== "clinic_admin") {
    throw new Error("هذه العملية متاحة لمدير العيادة فقط.");
  }
  const db = await openClinicDatabase();
  const result = await db.query(
    `SELECT id, username, display_name, role, active, created_at
     FROM users WHERE clinic_id = ? ORDER BY role, display_name`,
    [activeSession.clinicId]
  );
  return result.values || [];
}

export async function createLocalUser(input) {
  if (!activeSession || activeSession.role !== "clinic_admin") {
    throw new Error("هذه العملية متاحة لمدير العيادة فقط.");
  }
  const username = String(input?.username || "").trim().toLowerCase();
  const displayName = String(input?.display_name || "").trim();
  const role = String(input?.role || "");
  if (!/^[a-zA-Z0-9_.-]{3,40}$/.test(username) ||
      displayName.length < 2 || displayName.length > 160 ||
      !["doctor", "receptionist"].includes(role)) {
    throw new Error("بيانات حساب الموظف غير صالحة.");
  }
  const passwordHash = await hashPassword(String(input?.password || ""));
  const db = await openClinicDatabase();
  try {
    const result = await db.run(
      `INSERT INTO users
       (clinic_id, username, password_hash, role, display_name, active, created_at)
       VALUES (?, ?, ?, ?, ?, 1, ?)`,
      [activeSession.clinicId, username, passwordHash, role, displayName, new Date().toISOString()]
    );
    return { id: insertedId(result), username, display_name: displayName, role };
  } catch (error) {
    if (String(error?.message || "").toLowerCase().includes("unique")) {
      throw new Error("اسم المستخدم مستخدم بالفعل.");
    }
    throw error;
  }
}

