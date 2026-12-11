import { Capacitor } from "@capacitor/core";
import {
  createInitialClinic, hasInitialSetup, loginLocal, getLocalSession,
  logoutLocal, listLocalUsers, createLocalUser
} from "./local-auth.js";
import { createClinicRepository } from "./clinic-repository.js";
import { createLocalBillingRepository } from "./local-billing.js";
import { openClinicDatabase } from "./local-database.js";
import { createEncryptedBackup, restoreEncryptedBackup } from "./local-backup.js";

const rows = result => result?.values || [];
const json = value => ({ ok: true, ...value });
const bodyOf = options => {
  if (!options?.body) return {};
  try { return JSON.parse(options.body); } catch { return {}; }
};
const fail = (message, status = 400) => ({ __error: message, __status: status });

export function isClinicNative() {
  return Capacitor.isNativePlatform();
}

export async function clinicLocalSetupRequired() {
  return !(await hasInitialSetup());
}

export function createLocalApi() {
  let token = null;
  let session = null;
  const current = () => {
    if (!token || !session || token !== session.token) throw new Error("انتهت جلسة الدخول. سجل الدخول مرة أخرى.");
    return session.context;
  };
  const repos = () => {
    const context = current();
    return {
      clinic: createClinicRepository(context),
      billing: createLocalBillingRepository(context),
      context
    };
  };
  const requireLicense = async feature => {
    const { context } = repos();
    const db = await openClinicDatabase();
    const result = await db.query(
      "SELECT status, expires_at, license_payload FROM licenses WHERE clinic_id = ? LIMIT 1",
      [context.clinicId]
    );
    const license = rows(result)[0];
    if (!license || license.status !== "active" || !license.expires_at ||
        new Date(license.expires_at).getTime() <= Date.now()) {
      throw new Error("العيادة غير مفعلة أو انتهت صلاحية الترخيص. أدخل كود تفعيل صالحاً.");
    }
    let payload = {};
    try { payload = JSON.parse(license.license_payload || "{}"); } catch {}
    if (!Array.isArray(payload.features) || !payload.features.includes(feature)) {
      throw new Error("الميزة غير متاحة في ترخيص العيادة الحالي.");
    }
  };

  async function request(path, options = {}) {
    const method = String(options.method || "GET").toUpperCase();
    const [pathname, queryString = ""] = path.split("?");
    const query = new URLSearchParams(queryString);
    const body = bodyOf(options);
    try {
      if (pathname === "/auth/setup" && method === "POST") {
        const result = await createInitialClinic(body);
        session = { context: { clinicId: result.clinic.id, userId: result.user.id, role: result.user.role } };
        token = "local-" + crypto.randomUUID();
        session.token = token;
        return json({ token, user: result.user, clinic: result.clinic });
      }
      if (pathname === "/auth/login" && method === "POST") {
        const result = await loginLocal(body.username, body.password);
        const context = getLocalSession();
        token = "local-" + crypto.randomUUID();
        session = { token, context };
        return json({ token, user: result.user, clinic: result.clinic });
      }
      if (pathname === "/auth/me" && method === "GET") {
        const { context } = repos();
        const db = await openClinicDatabase();
        const clinicResult = await db.query("SELECT name FROM clinics WHERE id = ?", [context.clinicId]);
        const userResult = await db.query(
          "SELECT username, display_name, role FROM users WHERE id = ? AND clinic_id = ?",
          [context.userId, context.clinicId]
        );
        const user = rows(userResult)[0];
        if (!user) throw new Error("الحساب غير موجود.");
        return json({ user: { id: context.userId, ...user }, clinic: { id: context.clinicId, name: rows(clinicResult)[0]?.name || "" } });
      }
      if (pathname === "/auth/logout" && method === "POST") {
        logoutLocal(); token = null; session = null; return json({});
      }
      if (pathname === "/patients" && method === "GET") {
        await requireLicense("patients");
        const { clinic } = repos();
        return json({ items: await clinic.listPatients(query.get("q") || "") });
      }
      if (pathname === "/patients" && method === "POST") {
        await requireLicense("patients");
        const { clinic } = repos();
        return json(await clinic.createPatient(body));
      }
      if (pathname === "/doctors" && method === "GET") {
        await requireLicense("appointments");
        const { clinic } = repos();
        return json({ items: await clinic.listDoctors() });
      }
      if (pathname === "/appointments" && method === "GET") {
        await requireLicense("appointments");
        const { clinic } = repos();
        return json({ items: await clinic.listAppointments() });
      }
      if (pathname === "/appointments" && method === "POST") {
        await requireLicense("appointments");
        const { clinic } = repos();
        return json(await clinic.createAppointment(body));
      }
      const appointmentStatus = pathname.match(/^\/appointments\/(\d+)$/);
      if (appointmentStatus && method === "PATCH") {
        await requireLicense("appointments");
        const { clinic } = repos();
        return json(await clinic.updateAppointmentStatus(appointmentStatus[1], body.status));
      }
      if (pathname === "/visits" && method === "GET") {
        await requireLicense("visits");
        const { clinic } = repos();
        return json({ items: await clinic.listVisits(query.get("patient_id") || null) });
      }
      if (pathname === "/visits" && method === "POST") {
        await requireLicense("visits");
        const { clinic } = repos();
        return json(await clinic.createVisit(body));
      }
      if (pathname === "/invoices" && method === "GET") {
        await requireLicense("invoices");
        const { billing } = repos();
        const items = await billing.listInvoices(query.get("q") || "");
        return json({ items: items.map(item => ({
          ...item, remaining_minor: Number(item.due_minor || 0)
        })) });
      }
      if (pathname === "/invoices" && method === "POST") {
        await requireLicense("invoices");
        const { billing } = repos();
        return json(await billing.createInvoice(body));
      }
      const payment = pathname.match(/^\/invoices\/(\d+)\/payments$/);
      if (payment && method === "POST") {
        await requireLicense("invoices");
        const { billing } = repos();
        return json(await billing.addPayment({ ...body, invoice_id: Number(payment[1]) }));
      }
      if (pathname === "/license/status" && method === "GET") {
        const { context } = repos();
        const db = await openClinicDatabase();
        const result = await db.query(
          "SELECT status, expires_at, license_payload FROM licenses WHERE clinic_id = ?",
          [context.clinicId]
        );
        const license = rows(result)[0];
        let payload = {};
        try { payload = JSON.parse(license?.license_payload || "{}"); } catch {}
        const active = license?.status === "active" && license.expires_at &&
          new Date(license.expires_at).getTime() > Date.now();
        return json({
          status: active ? "active" : "not_activated",
          expires_at: active ? license.expires_at : null,
          features: active && Array.isArray(payload.features) ? payload.features : [],
          plan: active ? (payload.plan || "licensed") : null
        });
      }
      if (pathname === "/license/activate" && method === "POST") {
        throw new Error("تفعيل Ed25519 المحلي غير مهيأ بعد. لن نقبل كوداً غير متحقق منه أو نتجاوز التوقيع.");
      }
      if (pathname === "/reports/financial" && method === "GET") {
        await requireLicense("reports");
        const { context } = repos();
        if (context.role !== "clinic_admin") throw new Error("التقرير متاح لمدير العيادة فقط.");
        const date = query.get("date") || new Date().toISOString().slice(0, 10);
        const db = await openClinicDatabase();
        const invoices = await db.query(
          "SELECT COUNT(*) AS count, COALESCE(SUM(total_minor),0) AS total_minor FROM invoices WHERE clinic_id = ? AND substr(created_at,1,10) = ? AND status != 'void'",
          [context.clinicId, date]
        );
        const payments = await db.query(
          "SELECT COUNT(*) AS count, COALESCE(SUM(amount_minor),0) AS total_minor FROM payments WHERE clinic_id = ? AND substr(paid_at,1,10) = ?",
          [context.clinicId, date]
        );
        const outstanding = await db.query(
          "SELECT COALESCE(SUM(i.total_minor - COALESCE(p.paid,0)),0) AS total FROM invoices i LEFT JOIN (SELECT invoice_id, SUM(amount_minor) AS paid FROM payments WHERE clinic_id = ? GROUP BY invoice_id) p ON p.invoice_id = i.id WHERE i.clinic_id = ? AND i.status != 'void'",
          [context.clinicId, context.clinicId]
        );
        return json({ invoices: rows(invoices)[0], payments: rows(payments)[0], outstanding_minor: Number(rows(outstanding)[0]?.total || 0) });
      }
      if (pathname === "/users" && method === "GET") {
        await requireLicense("staff");
        return json({ items: await listLocalUsers() });
      }
      if (pathname === "/users" && method === "POST") {
        await requireLicense("staff");
        return json(await createLocalUser(body));
      }
      if (pathname === "/admin/backup" && method === "POST") {
        const { context } = repos();
        if (context.role !== "clinic_admin") throw new Error("النسخ الاحتياطي متاح لمدير العيادة فقط.");
        const backup = await createEncryptedBackup(context.clinicId, body.passphrase);
        return new Response(backup, { status: 200, headers: { "Content-Type": "application/octet-stream", "Content-Disposition": 'attachment; filename="clinic-backup.enc"' } });
      }
      if (pathname === "/admin/restore" && method === "POST") {
        const { context } = repos();
        if (context.role !== "clinic_admin") throw new Error("استعادة النسخة متاحة لمدير العيادة فقط.");
        const result = await restoreEncryptedBackup(context.clinicId, body.passphrase, body.backup);
        logoutLocal(); token = null; session = null;
        return json(result);
      }
      throw new Error("المسار المحلي غير مدعوم: " + pathname);
    } catch (error) {
      const response = new Response(JSON.stringify({ error: error.message || "حدث خطأ" }), {
        status: /يلزم تسجيل الدخول|انتهت جلسة/.test(error.message || "") ? 401 : 400,
        headers: { "Content-Type": "application/json" }
      });
      return response;
    }
  }
  return { request };
}
