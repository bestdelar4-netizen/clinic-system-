import { openClinicDatabase } from "./local-database.js";

const rows = result => result?.values || [];
const now = () => new Date().toISOString();
const ROLES = ["clinic_admin", "doctor", "receptionist"];

function requireContext(context, allowedRoles) {
  if (!context?.clinicId || !context?.userId || !context?.role) {
    throw new Error("يلزم تسجيل الدخول قبل تنفيذ العملية.");
  }
  if (!allowedRoles.includes(context.role)) {
    throw new Error("ليس لديك صلاحية لتنفيذ هذا الإجراء.");
  }
}

function insertedId(result) {
  return result?.changes?.lastId ?? result?.lastId ?? result?.changes?.insertId ?? null;
}

function positiveInteger(value, label) {
  const number = Number(value);
  if (!Number.isSafeInteger(number) || number <= 0) {
    throw new Error(label);
  }
  return number;
}

function nonNegativeInteger(value, label) {
  const number = Number(value);
  if (!Number.isSafeInteger(number) || number < 0) {
    throw new Error(label);
  }
  return number;
}

function invoiceNumber(clinicId) {
  const suffix = globalThis.crypto?.randomUUID?.().replaceAll("-", "").slice(0, 10)
    || Math.random().toString(36).slice(2, 12);
  return `INV-${clinicId}-${Date.now()}-${suffix}`;
}

/**
 * Offline billing operations. All money is stored as integer minor units
 * (for EGP, piastres) to avoid floating-point rounding errors.
 */
export function createLocalBillingRepository(context) {
  const clinicId = Number(context?.clinicId);
  const userId = Number(context?.userId);
  const role = context?.role;

  const assert = allowed => requireContext({ clinicId, userId, role }, allowed);

  return {
    async listInvoices(search = "") {
      assert(ROLES);
      const db = await openClinicDatabase();
      const term = `%${String(search).trim()}%`;
      const result = await db.query(
        `SELECT i.id, i.patient_id, p.full_name AS patient_name,
                i.invoice_number, i.subtotal_minor, i.discount_minor, i.total_minor,
                i.status, i.created_at,
                COALESCE(SUM(pay.amount_minor), 0) AS paid_minor,
                i.total_minor - COALESCE(SUM(pay.amount_minor), 0) AS due_minor
         FROM invoices i
         JOIN patients p ON p.id = i.patient_id AND p.clinic_id = i.clinic_id
         LEFT JOIN payments pay ON pay.invoice_id = i.id AND pay.clinic_id = i.clinic_id
         WHERE i.clinic_id = ?
           AND (p.full_name LIKE ? OR i.invoice_number LIKE ?)
         GROUP BY i.id
         ORDER BY i.created_at DESC, i.id DESC
         LIMIT 1000`,
        [clinicId, term, term]
      );
      return rows(result);
    },

    async getInvoice(invoiceId) {
      assert(ROLES);
      const id = positiveInteger(invoiceId, "رقم الفاتورة غير صالح.");
      const db = await openClinicDatabase();
      const invoiceResult = await db.query(
        `SELECT i.id, i.patient_id, p.full_name AS patient_name,
                i.invoice_number, i.subtotal_minor, i.discount_minor, i.total_minor,
                i.status, i.created_at,
                COALESCE((SELECT SUM(amount_minor) FROM payments
                          WHERE invoice_id = i.id AND clinic_id = i.clinic_id), 0) AS paid_minor
         FROM invoices i
         JOIN patients p ON p.id = i.patient_id AND p.clinic_id = i.clinic_id
         WHERE i.id = ? AND i.clinic_id = ? LIMIT 1`,
        [id, clinicId]
      );
      const invoice = rows(invoiceResult)[0];
      if (!invoice) throw new Error("الفاتورة غير موجودة في هذه العيادة.");

      const itemsResult = await db.query(
        `SELECT id, description, quantity_milli, unit_price_minor, line_total_minor
         FROM invoice_items WHERE invoice_id = ? AND clinic_id = ? ORDER BY id`,
        [id, clinicId]
      );
      const paymentsResult = await db.query(
        `SELECT id, amount_minor, method, reference, received_by, paid_at
         FROM payments WHERE invoice_id = ? AND clinic_id = ? ORDER BY paid_at DESC, id DESC`,
        [id, clinicId]
      );
      return {
        ...invoice,
        due_minor: Number(invoice.total_minor) - Number(invoice.paid_minor),
        items: rows(itemsResult),
        payments: rows(paymentsResult)
      };
    },

    async createInvoice(input) {
      assert(ROLES);
      const patientId = positiveInteger(input?.patient_id, "اختر مريضاً صحيحاً.");
      const items = Array.isArray(input?.items) ? input.items : [];
      if (!items.length || items.length > 100) {
        throw new Error("الفاتورة يجب أن تحتوي على صنف واحد على الأقل.");
      }

      const normalizedItems = items.map(item => {
        const description = String(item?.description || "").trim();
        if (!description || description.length > 240) {
          throw new Error("اكتب وصفاً صحيحاً لكل بند في الفاتورة.");
        }
        const quantityMilli = positiveInteger(item?.quantity_milli, "الكمية غير صالحة.");
        const unitPriceMinor = nonNegativeInteger(item?.unit_price_minor, "سعر الوحدة غير صالح.");
        const lineTotalMinor = Math.round((quantityMilli * unitPriceMinor) / 1000);
        if (!Number.isSafeInteger(lineTotalMinor)) {
          throw new Error("قيمة أحد بنود الفاتورة أكبر من الحد المسموح.");
        }
        return { description, quantityMilli, unitPriceMinor, lineTotalMinor };
      });

      const subtotalMinor = normalizedItems.reduce((sum, item) => sum + item.lineTotalMinor, 0);
      const discountMinor = nonNegativeInteger(input?.discount_minor ?? 0, "الخصم غير صالح.");
      if (!Number.isSafeInteger(subtotalMinor) || discountMinor > subtotalMinor) {
        throw new Error("الخصم لا يمكن أن يتجاوز إجمالي الفاتورة.");
      }
      const totalMinor = subtotalMinor - discountMinor;
      const db = await openClinicDatabase();
      const patient = await db.query(
        "SELECT id FROM patients WHERE id = ? AND clinic_id = ?",
        [patientId, clinicId]
      );
      if (!rows(patient).length) throw new Error("المريض غير موجود في هذه العيادة.");

      const createdAt = now();
      const number = invoiceNumber(clinicId);
      await db.beginTransaction();
      try {
        const result = await db.run(
          `INSERT INTO invoices
           (clinic_id, patient_id, invoice_number, subtotal_minor, discount_minor,
            total_minor, status, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
          [clinicId, patientId, number, subtotalMinor, discountMinor, totalMinor,
            totalMinor === 0 ? "paid" : "unpaid", userId, createdAt]
        );
        const id = insertedId(result);
        if (!id) throw new Error("تعذر إنشاء الفاتورة.");

        for (const item of normalizedItems) {
          await db.run(
            `INSERT INTO invoice_items
             (clinic_id, invoice_id, description, quantity_milli, unit_price_minor, line_total_minor)
             VALUES (?, ?, ?, ?, ?, ?)`,
            [clinicId, id, item.description, item.quantityMilli,
              item.unitPriceMinor, item.lineTotalMinor]
          );
        }
        await db.commitTransaction();
        return {
          id: Number(id),
          invoice_number: number,
          subtotal_minor: subtotalMinor,
          discount_minor: discountMinor,
          total_minor: totalMinor,
          status: totalMinor === 0 ? "paid" : "unpaid"
        };
      } catch (error) {
        await db.rollbackTransaction();
        throw error;
      }
    },

    async addPayment(input) {
      assert(["clinic_admin", "receptionist"]);
      const invoiceId = positiveInteger(input?.invoice_id, "رقم الفاتورة غير صالح.");
      const amountMinor = positiveInteger(input?.amount_minor, "قيمة الدفعة يجب أن تكون أكبر من صفر.");
      const method = String(input?.method || "cash").trim();
      const reference = String(input?.reference || "").trim();
      const allowedMethods = ["cash", "card", "bank_transfer", "wallet", "other"];
      if (!allowedMethods.includes(method) || reference.length > 160) {
        throw new Error("طريقة الدفع أو مرجع العملية غير صالح.");
      }

      const db = await openClinicDatabase();
      await db.beginTransaction();
      try {
        const invoiceResult = await db.query(
          `SELECT id, total_minor, status FROM invoices
           WHERE id = ? AND clinic_id = ? LIMIT 1`,
          [invoiceId, clinicId]
        );
        const invoice = rows(invoiceResult)[0];
        if (!invoice || invoice.status === "void") {
          throw new Error("الفاتورة غير موجودة أو ملغاة.");
        }
        const paidResult = await db.query(
          "SELECT COALESCE(SUM(amount_minor), 0) AS paid FROM payments WHERE invoice_id = ? AND clinic_id = ?",
          [invoiceId, clinicId]
        );
        const paid = Number(rows(paidResult)[0]?.paid || 0);
        const due = Number(invoice.total_minor) - paid;
        if (amountMinor > due) {
          throw new Error("قيمة الدفعة أكبر من المبلغ المتبقي على الفاتورة.");
        }

        const paidAt = now();
        const paymentResult = await db.run(
          `INSERT INTO payments
           (clinic_id, invoice_id, amount_minor, method, reference, received_by, paid_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)`,
          [clinicId, invoiceId, amountMinor, method, reference, userId, paidAt]
        );
        const paymentId = insertedId(paymentResult);
        if (!paymentId) throw new Error("تعذر تسجيل الدفعة.");

        const newPaid = paid + amountMinor;
        const status = newPaid >= Number(invoice.total_minor) ? "paid" : "partially_paid";
        await db.run(
          "UPDATE invoices SET status = ? WHERE id = ? AND clinic_id = ?",
          [status, invoiceId, clinicId]
        );
        await db.commitTransaction();
        return { id: Number(paymentId), invoice_id: invoiceId, amount_minor: amountMinor, status };
      } catch (error) {
        await db.rollbackTransaction();
        throw error;
      }
    }
  };
}
