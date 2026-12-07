// برنامج العيادة على جوجل شيت - الصق هذا الملف باسم Code.gs
var H = {
  Patients: ['id', 'name', 'phone'],
  Visits: ['pid', 'date'],
  Appts: ['id', 'pid', 'date', 'time', 'note', 'done'],
  Notes: ['id', 'pid', 'date', 'complaint', 'rx']
};

function doGet() {
  return HtmlService.createHtmlOutputFromFile('index')
    .setTitle('سجل العيادة')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1');
}

function sh_(n) {
  var ss = SpreadsheetApp.getActive(), s = ss.getSheetByName(n);
  if (!s) {
    s = ss.insertSheet(n);
    s.appendRow(H[n]);
    s.getRange(1, 1, 1, H[n].length).setFontWeight('bold');
    s.getRange(2, 1, s.getMaxRows() - 1, H[n].length).setNumberFormat('@');
    s.setFrozenRows(1);
  }
  return s;
}

function rows_(n) {
  var v = sh_(n).getDataRange().getValues();
  v.shift();
  return v.filter(function (r) { return r[0] !== ''; })
    .map(function (r) { return r.map(function (c) { return String(c); }); });
}

function append_(n, row) {
  var s = sh_(n), r = s.getLastRow() + 1, rg = s.getRange(r, 1, 1, row.length);
  rg.setNumberFormat('@');
  rg.setValues([row]);
}

function delRows_(n, col, val) {
  var s = sh_(n), v = s.getDataRange().getValues();
  for (var i = v.length - 1; i >= 1; i--) {
    if (String(v[i][col]) === String(val)) s.deleteRow(i + 1);
  }
}

function lock_(f) {
  var l = LockService.getScriptLock();
  l.waitLock(15000);
  try { return f(); } finally { l.releaseLock(); }
}

function id_() { return Utilities.getUuid().slice(0, 8); }

function getData() {
  var vis = {}, nts = {};
  rows_('Notes').forEach(function (r) { (nts[r[1]] = nts[r[1]] || []).push({ id: r[0], date: r[2], complaint: r[3], rx: r[4] }); });
  rows_('Visits').forEach(function (r) { (vis[r[0]] = vis[r[0]] || []).push(r[1]); });
  return {
    patients: rows_('Patients').map(function (r) {
      return { id: r[0], name: r[1], phone: r[2], visits: vis[r[0]] || [], notes: nts[r[0]] || [] };
    }),
    appts: rows_('Appts').map(function (r) {
      return { id: r[0], pid: r[1], date: r[2], time: r[3], note: r[4], done: r[5] === '1' };
    })
  };
}

function addPatient(name, phone) {
  return lock_(function () {
    var id = id_();
    append_('Patients', [id, String(name), String(phone)]);
    return { id: id };
  });
}

function delPatient(id) {
  return lock_(function () {
    delRows_('Patients', 0, id);
    delRows_('Visits', 0, id);
    delRows_('Appts', 1, id);
    delRows_('Notes', 1, id);
    return { ok: true };
  });
}

function addVisit(pid, date) {
  return lock_(function () {
    var exists = rows_('Visits').some(function (r) { return r[0] === pid && r[1] === date; });
    if (!exists) append_('Visits', [pid, date]);
    return { ok: true };
  });
}

function addAppt(o) {
  return lock_(function () {
    var id = id_();
    append_('Appts', [id, String(o.pid), String(o.date), String(o.time || ''), String(o.note || ''), '0']);
    return { id: id };
  });
}

function came(id) {
  return lock_(function () {
    var s = sh_('Appts'), v = s.getDataRange().getValues();
    for (var i = 1; i < v.length; i++) {
      if (String(v[i][0]) === id) {
        s.getRange(i + 1, 6).setValue('1');
        var pid = String(v[i][1]), date = String(v[i][2]);
        var exists = rows_('Visits').some(function (r) { return r[0] === pid && r[1] === date; });
        if (!exists) append_('Visits', [pid, date]);
        break;
      }
    }
    return { ok: true };
  });
}

function delAppt(id) {
  return lock_(function () { delRows_('Appts', 0, id); return { ok: true }; });
}

function addNote(pid, o) {
  return lock_(function () {
    append_('Notes', [id_(), String(pid), String(o.date), String(o.complaint || ''), String(o.rx || '')]);
    var exists = rows_('Visits').some(function (r) { return r[0] === pid && r[1] === o.date; });
    if (!exists) append_('Visits', [String(pid), String(o.date)]);
    return { ok: true };
  });
}

function delNote(id) {
  return lock_(function () { delRows_('Notes', 0, id); return { ok: true }; });
}
