import { openClinicDatabase } from "./local-database.js";

const now = () => new Date().toISOString();
const rows = result => result?.values || [];
const requireRole = (context, roles) => {
  if (!context?.clinicId || !context?.userId || !context?.role) {
    throw new Error("يلزم تسجيل الدخول قبل تنفيذ العملية.");
  }
  if (!roles.includes(context.role)) {
    throw new Error("ليس لديك صلاحية لتنفيذ هذا الإجراء.");
  }
};

export function createClinicRepository(context) {
  const clinicId = Number(context?.clinicId);
  const userId = Number(context?.userId);
  const role = context?.role;

  const assert = roles => requireRole({ clinicId, userId, role }, roles);

  return {
    async listPatients(search = "") {
      assert(["clinic_admin", "doctor", "receptionist"]);
      const db = await openClinicDatabase();
      const term = `%${String(search).trim()}%`;
      const result = await db.query(
        `SELECT id, full_name, phone, birth_date, sex, notes, created_at, updated_at
         FROM patients
         WHERE clinic_id = ? AND (full_name LIKE ? OR phone LIKE ?)
         ORDER BY full_name COLLATE NOCASE LIMIT 1000`,
        [clinicId, term, term]
      );
      return rows(result);
    },

    async createPatient(input) {
      assert(["clinic_admin", "doctor", "receptionist"]);
      const fullName = String(input?.full_name || "").trim();
      const phone = String(input?.phone || "").trim();
      if (!fullName || fullName.length > 160 || phone.length > 40) {
        throw new Error("اسم المريض أو رقم الهاتف غير صالح.");
      }
      const timestamp = now();
      const db = await openClinicDatabase();
      const result = await db.run(
        `INSERT INTO patients
         (clinic_id, full_name, phone, created_by, created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, ?)`,
        [clinicId, fullName, phone, userId, timestamp, timestamp]
      );
      return { id: result.changes?.lastId ?? result.lastId, full_name: fullName, phone };
    },

    async listDoctors() {
      assert(["clinic_admin", "doctor", "receptionist"]);
      const db = await openClinicDatabase();
      const result = await db.query(
        `SELECT id, display_name FROM users
         WHERE clinic_id = ? AND role = 'doctor' AND active = 1
         ORDER BY display_name COLLATE NOCASE`,
        [clinicId]
      );
      return rows(result);
    },

    async listAppointments() {
      assert(["clinic_admin", "doctor", "receptionist"]);
      const db = await openClinicDatabase();
      const doctorFilter = role === "doctor" ? " AND a.doctor_id = ?" : "";
      const values = role === "doctor" ? [clinicId, userId] : [clinicId];
      const result = await db.query(
        `SELECT a.id, a.patient_id, p.full_name AS patient_name,
                a.doctor_id, u.display_name AS doctor_name, a.starts_at,
                a.status, a.reason, a.created_at
         FROM appointments a
         JOIN patients p ON p.id = a.patient_id AND p.clinic_id = a.clinic_id
         LEFT JOIN users u ON u.id = a.doctor_id AND u.clinic_id = a.clinic_id
         WHERE a.clinic_id = ?${doctorFilter}
         ORDER BY a.starts_at DESC LIMIT 1000`,
        values
      );
      return rows(result);
    },

    async createAppointment(input) {
      assert(["clinic_admin", "doctor", "receptionist"]);
      const patientId = Number(input?.patient_id);
      const doctorId = role === "doctor" ? userId : Number(input?.doctor_id);
      const startsAt = String(input?.starts_at || "").trim();
      const reason = String(input?.reason || "").trim();
      if (!Number.isSafeInteger(patientId) || patientId <= 0 ||
          !Number.isSafeInteger(doctorId) || doctorId <= 0 ||
          !startsAt || reason.length > 500) {
        throw new Error("بيانات الموعد غير مكتملة أو غير صالحة.");
      }
      const db = await openClinicDatabase();
      const patient = await db.query(
        "SELECT id FROM patients WHERE id = ? AND clinic_id = ?",
        [patientId, clinicId]
      );
      const doctor = await db.query(
        "SELECT id FROM users WHERE id = ? AND clinic_id = ? AND role = 'doctor' AND active = 1",
        [doctorId, clinicId]
      );
      if (!rows(patient).length || !rows(doctor).length) {
        throw new Error("المريض أو الطبيب غير موجود في هذه العيادة.");
      }
      const result = await db.run(
        `INSERT INTO appointments
         (clinic_id, patient_id, doctor_id, starts_at, reason, created_by, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?)`,
        [clinicId, patientId, doctorId, startsAt, reason, userId, now()]
      );
      return { id: result.changes?.lastId ?? result.lastId };
    },

    async updateAppointmentStatus(appointmentId, status) {
      assert(["clinic_admin", "doctor", "receptionist"]);
      const allowed = ["scheduled", "checked_in", "completed", "cancelled", "no_show"];
      const id = Number(appointmentId);
      if (!Number.isSafeInteger(id) || id <= 0 || !allowed.includes(status)) {
        throw new Error("بيانات تحديث الموعد غير صالحة.");
      }
      const db = await openClinicDatabase();
      const doctorFilter = role === "doctor" ? " AND doctor_id = ?" : "";
      const values = role === "doctor"
        ? [status, id, clinicId, userId]
        : [status, id, clinicId];
      const result = await db.run(
        `UPDATE appointments SET status = ?
         WHERE id = ? AND clinic_id = ?${doctorFilter}`,
        values
      );
      if (!(result.changes?.changes ?? result.changes ?? 0)) {
        throw new Error("الموعد غير موجود أو ليس لديك صلاحية تعديله.");
      }
      return { id, status };
    },

    async listVisits(patientId = null) {
      assert(["clinic_admin", "doctor"]);
      const db = await openClinicDatabase();
      const filters = ["v.clinic_id = ?"];
      const values = [clinicId];
      if (patientId) {
        filters.push("v.patient_id = ?");
        values.push(Number(patientId));
      }
      if (role === "doctor") {
        filters.push("v.doctor_id = ?");
        values.push(userId);
      }
      const result = await db.query(
        `SELECT v.id, v.patient_id, p.full_name AS patient_name,
                v.doctor_id, u.display_name AS doctor_name, v.appointment_id,
                v.complaint, v.diagnosis, v.prescription, v.visit_at
         FROM visits v
         JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
         LEFT JOIN users u ON u.id = v.doctor_id AND u.clinic_id = v.clinic_id
         WHERE ${filters.join(" AND ")}
         ORDER BY v.visit_at DESC, v.id DESC LIMIT 500`,
        values
      );
      return rows(result);
    },

    async createVisit(input) {
      assert(["clinic_admin", "doctor"]);
      const patientId = Number(input?.patient_id);
      const complaint = String(input?.complaint || "").trim();
      const diagnosis = String(input?.diagnosis || "").trim();
      const prescription = String(input?.prescription || "").trim();
      if (!Number.isSafeInteger(patientId) || patientId <= 0 ||
          [complaint, diagnosis, prescription].some(value => value.length > 5000)) {
        throw new Error("بيانات الزيارة غير صالحة.");
      }
      const db = await openClinicDatabase();
      const patient = await db.query(
        "SELECT id FROM patients WHERE id = ? AND clinic_id = ?",
        [patientId, clinicId]
      );
      if (!rows(patient).length) throw new Error("المريض غير موجود في هذه العيادة.");
      const timestamp = now();
      const result = await db.run(
        `INSERT INTO visits
         (clinic_id, patient_id, doctor_id, complaint, diagnosis, prescription, visit_at, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
        [clinicId, patientId, userId, complaint, diagnosis, prescription, timestamp, timestamp]
      );
      return { id: result.changes?.lastId ?? result.lastId, patient_id: patientId, doctor_id: userId };
    }
  };
}
