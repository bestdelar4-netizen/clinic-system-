import test from "node:test";
import assert from "node:assert/strict";
import { webcrypto } from "node:crypto";
import { createEncryptedBackup, restoreEncryptedBackup } from "../src/android/local-backup.js";

globalThis.crypto ??= webcrypto;
const clinicId = 7;
const password = "ClinicPro-Test-2026!";

function makeDb() {
  const tables = {
    clinics: [{ id: clinicId, name: "عيادة الاختبار", active: 1, created_at: "2026-01-01" }],
    users: [], patients: [], appointments: [], visits: [],
    invoices: [], invoice_items: [], payments: [], licenses: [], audit_logs: []
  };
  const snapshot = () => structuredClone(tables);
  let beforeTransaction;
  return {
    tables,
    async query(sql, args = []) {
      if (sql.includes("FROM clinics WHERE id")) return { values: tables.clinics.filter(row => row.id === args[0]) };
      const name = sql.match(/FROM ([a-z_]+)/i)?.[1];
      return { values: (tables[name] || []).filter(row => row.clinic_id === args[0]) };
    },
    async execute(sql) {
      if (sql === "BEGIN IMMEDIATE") beforeTransaction = snapshot();
      if (sql === "ROLLBACK" && beforeTransaction) {
        for (const name of Object.keys(tables)) tables[name] = beforeTransaction[name];
      }
    },
    async run(sql, args = []) {
      const deletion = sql.match(/^DELETE FROM ([a-z_]+) WHERE clinic_id/i);
      if (deletion) {
        const name = deletion[1];
        tables[name] = tables[name].filter(row => row.clinic_id !== args[0]);
        return;
      }
      const insertion = sql.match(/^INSERT INTO ([a-z_]+) \(([^)]+)\) VALUES/i);
      if (insertion) {
        const name = insertion[1];
        const columns = insertion[2].split(",");
        const row = Object.fromEntries(columns.map((column, index) => [column, args[index]]));
        tables[name].push(row);
      }
    }
  };
}

test("exports and restores a valid encrypted backup", async () => {
  const source = makeDb();
  source.tables.patients.push({ id: 11, clinic_id: clinicId, full_name: "اختبار", phone: "0100" });
  const file = await createEncryptedBackup(clinicId, password, source);
  const target = makeDb();
  target.tables.patients.push({ id: 99, clinic_id: clinicId, full_name: "قديم", phone: "" });
  const result = await restoreEncryptedBackup(clinicId, password, file, target);
  assert.equal(result.restored, true);
  assert.equal(target.tables.patients.length, 1);
  assert.equal(target.tables.patients[0].id, 11);
});

test("rejects an incorrect backup password without changing data", async () => {
  const source = makeDb();
  const file = await createEncryptedBackup(clinicId, password, source);
  const target = makeDb();
  target.tables.patients.push({ id: 44, clinic_id: clinicId, full_name: "لا تحذف", phone: "" });
  await assert.rejects(
    restoreEncryptedBackup(clinicId, "Wrong-Password-2026!", file, target),
    /تعذر فك النسخة/
  );
  assert.equal(target.tables.patients[0].id, 44);
});

test("rejects a corrupted backup envelope without changing data", async () => {
  const source = makeDb();
  const file = await createEncryptedBackup(clinicId, password, source);
  const damaged = JSON.parse(file);
  damaged.ciphertext = damaged.ciphertext.slice(0, -4) + "AAAA";
  const target = makeDb();
  target.tables.patients.push({ id: 55, clinic_id: clinicId, full_name: "محفوظ", phone: "" });
  await assert.rejects(
    restoreEncryptedBackup(clinicId, password, JSON.stringify(damaged), target),
    /تعذر فك النسخة/
  );
  assert.equal(target.tables.patients[0].id, 55);
});

test("rejects malformed JSON before opening the database", async () => {
  await assert.rejects(
    restoreEncryptedBackup(clinicId, password, "{broken-json"),
    /ليس ملف Clinic Pro صالحاً/
  );
});
