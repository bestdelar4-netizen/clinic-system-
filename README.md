# Clinic Pro — سجل العيادة

نظام لإدارة العيادات باللغة العربية. يجري تطوير المشروع تدريجياً لتحويل النسخة التجريبية إلى منتج متعدد العيادات مع حسابات وصلاحيات وفواتير وتقارير ونسخ احتياطي وتفعيل مستقل لكل عيادة.

## الحالة الحالية

- `web/index.html`: لوحة Clinic Pro الجديدة بالعربية، وتعمل من خلال خادم Flask وتستخدم واجهات API.
- `clinic.html` و`www/index.html`: الواجهة التجريبية القديمة، وتخزن البيانات محلياً في المتصفح.
- `server/app.py`: بداية واجهة API بخادم Flask وقاعدة SQLite، مع حسابات مستخدمين، أدوار، رموز دخول، ونطاق بيانات مرتبط بالعيادة.
- `AUDIT_AND_ROADMAP.md`: تقرير الفحص وخطة التسليم.
- `server/README.md`: تعليمات تشغيل الـ API وحدوده الحالية.

## تشغيل النظام والواجهة الجديدة محلياً

يتطلب Python 3.10 أو أحدث:

```bash
cd server
python -m pip install -r requirements.txt
python -m flask --app app init-db
python -m flask --app app create-admin
python -m flask --app app run --host 127.0.0.1 --port 5000
```

سيطلب الأمر إنشاء اسم العيادة واسم مستخدم المدير وكلمة مرور قوية لا تقل عن 12 حرفاً. بعد التشغيل افتح `http://127.0.0.1:5000/` لتظهر لوحة التحكم وتسجيل الدخول.

## نقاط API المتاحة حالياً

- الدخول والخروج والتحقق من الحساب: `/api/auth/login`, `/api/auth/logout`, `/api/auth/me`.
- إدارة المستخدمين: `GET /api/users` لعرض الفريق و`POST /api/users` لإنشاء طبيب أو استقبال بواسطة المدير.
- المرضى: `GET/POST /api/patients`.
- المواعيد: `GET/POST /api/appointments`.
- الفواتير: `GET/POST /api/invoices` و`GET /api/invoices/<id>`.
- التحصيل: `POST /api/invoices/<id>/payments` للمدير والاستقبال.
- التقرير المالي: `GET /api/reports/financial?date=YYYY-MM-DD` للمدير.
- تفاصيل الحقول ووحدة العملة في `server/README.md`.

## الاختبارات

أضيفت اختبارات للفواتير والدفعات وعزل العيادات، مع GitHub Actions. لتشغيلها محلياً:

```bash
cd server
python -m unittest discover -s tests -v
```

لم يتم تأكيد نجاح تشغيل الاختبارات على GitHub بعد؛ راجع تبويب Actions قبل اعتبار هذه المرحلة مجتازة.

## تنبيه أمني مهم

الواجهة القديمة ليست مناسبة لتخزين بيانات مرضى حقيقية أو للاستخدام التجاري متعدد المستخدمين؛ لأنها تعتمد على `localStorage` ولا توفر تسجيل دخول أو عزل بيانات على الخادم.

واجهة Clinic Pro الجديدة مرتبطة بتسجيل الدخول والمرضى والفواتير والتحصيل والتقارير وحسابات الفريق. لكنها ما زالت مرحلة تأسيس وليست إصداراً إنتاجياً؛ فالنسخ الاحتياطي والاستعادة وتفعيل التراخيص واختبارات الأمان وتجهيز النشر ما زالت ضمن خطة التطوير. النسخ الاحتياطي والاستعادة وتفعيل التراخيص واختبارات الأمان وتجهيز النشر ما زالت ضمن خطة التطوير. لا تفتح الخادم على الإنترنت ولا تستخدم بيانات مرضى حقيقية قبل إكمال هذه المتطلبات ومراجعتها.

لا ترفع قاعدة البيانات أو كلمات المرور أو مفاتيح التوقيع أو أي بيانات مرضى إلى GitHub. راجع `.gitignore` قبل أي نشر.

## هوية التطبيق والأيقونة

- الأيقونة الطبية المتجهة في `assets/clinic-pro-icon.svg` وتُعرض داخل الواجهة وفي تبويب المتصفح.
- `web/manifest.webmanifest` يعرّف اسم التطبيق وألوانه ووضع العرض المستقل للمتصفحات الداعمة.
- `npm run sync:web` ينسخ الواجهة والأيقونة وملف manifest إلى `www/` قبل مزامنة Capacitor.
- اسم تطبيق Capacitor أصبح `Clinic Pro`. أُضيفت موارد Android الأصلية (أيقونة تكيفية وإصدار للأجهزة الأقدم) وسكربت تطبيقها بعد إنشاء مشروع Android.

بعد تجهيز Android SDK وJava على جهاز التطوير، نفّذ مرة واحدة:

```bash
npx cap add android
npm run sync:web
npm run android:icon
npx cap sync android
```

ثم افتح المشروع عبر `npm run android:open`. لم يُنشأ مجلد Android الأصلي أو APK حتى الآن، لذلك لا نعتبر حزمة الهاتف جاهزة قبل تنفيذ هذه الخطوات وبناء APK واختباره.

## العلامة التجارية

Eng-Seif Mohamed

## Windows standalone packaging

A Windows packaging foundation is available in `desktop/`:

- Run `desktop\\build_windows.bat` on Windows 10/11 with Python 3.10+.
- The distributable folder is `dist\\ClinicPro\\`; copy the whole folder, not only the EXE.
- The launcher binds to localhost only and stores its SQLite database and local settings in `%LOCALAPPDATA%\\ClinicPro\\`.
- GitHub Actions workflow `.github/workflows/clinic-windows-build.yml` builds a Windows artifact on pushes to `feature/clinic-pro` that touch application/build files, or by manual workflow dispatch.

This is a build pipeline foundation, not a verified release. Confirm a successful Actions run and test the artifact on a clean Windows machine before distributing it.

## Android standalone status

Capacitor currently packages the dashboard assets, but the dashboard still calls the Flask `/api` routes. A true independent Android release still requires an on-device SQLite implementation and migration of the dashboard's authentication, patients, appointments, visits, invoices, payments, reports, license and backup operations to local storage. Do not treat a webview-only APK as an offline standalone clinic system.
