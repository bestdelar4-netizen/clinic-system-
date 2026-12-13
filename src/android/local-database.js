import { Capacitor } from "@capacitor/core";
import { CapacitorSQLite, SQLiteConnection } from "@capacitor-community/sqlite";

const DATABASE_NAME = "clinic_pro";
const DATABASE_VERSION = 1;

const MIGRATIONS = {
  1: [
    `CREATE TABLE IF NOT EXISTS clinics (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL,
      active INTEGER NOT NULL DEFAULT 1,
      created_at TEXT NOT NULL
    )`,
    `CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      clinic_id INTEGER NOT NULL REFERENCES clinics(id),
      username TEXT NOT NULL,
      password_hash TEXT NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('clinic_admin','doctor','receptionist')),
      display_name TEXT NOT NULL,
      active INTEGER NOT NULL DEFAULT 1,
      created_at TEXT NOT NULL,
      UNIQUE(clinic_id, username)
    )`,
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_local_users_username ON users(username)",
    `CREATE TABLE IF NOT EXISTS patients (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      clinic_id INTEGER NOT NULL REFERENCES clinics(id),
      full_name TEXT NOT NULL,
      phone TEXT NOT NULL DEFAULT '',
      birth_date TEXT,
      sex TEXT,
      notes TEXT NOT NULL DEFAULT '',
      created_by INTEGER REFERENCES users(id),
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    )`,
    "CREATE INDEX IF NOT EXISTS idx_local_patients_name ON patients(clinic_id, full_name)",
    `CREATE TABLE IF NOT EXISTS appointments (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      clinic_id INTEGER NOT NULL REFERENCES clinics(id),
      patient_id INTEGER NOT NULL REFERENCES patients(id),
      doctor_id INTEGER REFERENCES users(id),
      starts_at TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'scheduled'
        CHECK(status IN ('scheduled','checked_in','completed','cancelled','no_show')),
      reason TEXT NOT NULL DEFAULT '',
      created_by INTEGER REFERENCES users(id),
      created_at TEXT NOT NULL
    )`,
    "CREATE INDEX IF NOT EXISTS idx_local_appointments_date ON appointments(clinic_id, starts_at)",
    `CREATE TABLE IF NOT EXISTS visits (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      clinic_id INTEGER NOT NULL REFERENCES clinics(id),
      patient_id INTEGER NOT NULL REFERENCES patients(id),
      doctor_id INTEGER REFERENCES users(id),
      appointment_id INTEGER REFERENCES appointments(id),
      complaint TEXT NOT NULL DEFAULT '',
      diagnosis TEXT NOT NULL DEFAULT '',
      prescription TEXT NOT NULL DEFAULT '',
      visit_at TEXT NOT NULL,
      created_at TEXT NOT NULL
    )`,
    `CREATE TABLE IF NOT EXISTS invoices (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      clinic_id INTEGER NOT NULL REFERENCES clinics(id),
      patient_id INTEGER NOT NULL REFERENCES patients(id),
      invoice_number TEXT NOT NULL,
      subtotal_minor INTEGER NOT NULL DEFAULT 0,
      discount_minor INTEGER NOT NULL DEFAULT 0,
      total_minor INTEGER NOT NULL DEFAULT 0,
      status TEXT NOT NULL DEFAULT 'unpaid'
        CHECK(status IN ('unpaid','partially_paid','paid','void')),
      created_by INTEGER REFERENCES users(id),
      created_at TEXT NOT NULL,
      UNIQUE(clinic_id, invoice_number)
    )`,
    `CREATE TABLE IF NOT EXISTS invoice_items (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      clinic_id INTEGER NOT NULL REFERENCES clinics(id),
      invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
      description TEXT NOT NULL,
      quantity_milli INTEGER NOT NULL CHECK(quantity_milli > 0),
      unit_price_minor INTEGER NOT NULL CHECK(unit_price_minor >= 0),
      line_total_minor INTEGER NOT NULL CHECK(line_total_minor >= 0)
    )`,
    "CREATE INDEX IF NOT EXISTS idx_local_invoice_items ON invoice_items(clinic_id, invoice_id)",
    `CREATE TABLE IF NOT EXISTS payments (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      clinic_id INTEGER NOT NULL REFERENCES clinics(id),
      invoice_id INTEGER NOT NULL REFERENCES invoices(id),
      amount_minor INTEGER NOT NULL CHECK(amount_minor > 0),
      method TEXT NOT NULL DEFAULT 'cash',
      reference TEXT NOT NULL DEFAULT '',
      received_by INTEGER REFERENCES users(id),
      paid_at TEXT NOT NULL
    )`,
    `CREATE TABLE IF NOT EXISTS licenses (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      clinic_id INTEGER NOT NULL UNIQUE REFERENCES clinics(id),
      license_code_hash TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'pending',
      expires_at TEXT,
      activated_at TEXT,
      license_payload TEXT NOT NULL DEFAULT '{}'
    )`,
    `CREATE TABLE IF NOT EXISTS audit_logs (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      clinic_id INTEGER NOT NULL REFERENCES clinics(id),
      user_id INTEGER REFERENCES users(id),
      action TEXT NOT NULL,
      entity_type TEXT NOT NULL,
      entity_id TEXT,
      created_at TEXT NOT NULL
    )`,
    `CREATE TABLE IF NOT EXISTS app_settings (
      key TEXT PRIMARY KEY,
      value TEXT NOT NULL
    )`
  ]
};

let sqlite;
let connection;
let opening;

async function getDatabase() {
  if (!Capacitor.isNativePlatform()) {
    throw new Error("قاعدة البيانات المحلية متاحة داخل تطبيق Android فقط.");
  }
  if (connection) return connection;
  if (opening) return opening;

  opening = (async () => {
    sqlite ??= new SQLiteConnection(CapacitorSQLite);
    await sqlite.checkConnectionsConsistency();

    const hasConnection = (await sqlite.isConnection(DATABASE_NAME, false)).result;
    connection = hasConnection
      ? await sqlite.retrieveConnection(DATABASE_NAME, false)
      : await sqlite.createConnection(DATABASE_NAME, false, "no-encryption", DATABASE_VERSION, false);

    const isOpen = (await connection.isDBOpen()).result;
    if (!isOpen) await connection.open();

    await connection.execute("PRAGMA foreign_keys = ON");
    const versionResult = await connection.query("PRAGMA user_version");
    let version = Number(versionResult.values?.[0]?.user_version || 0);

    for (let next = version + 1; next <= DATABASE_VERSION; next += 1) {
      const statements = MIGRATIONS[next];
      if (!statements) throw new Error(`Missing local database migration: ${next}`);
      for (const statement of statements) await connection.execute(statement);
      await connection.execute(`PRAGMA user_version = ${next}`);
      version = next;
    }

    return connection;
  })();

  try {
    return await opening;
  } catch (error) {
    connection = undefined;
    throw error;
  } finally {
    opening = undefined;
  }
}

export async function openClinicDatabase() {
  return getDatabase();
}

export async function closeClinicDatabase() {
  if (!connection) return;
  await connection.close();
  connection = undefined;
}
