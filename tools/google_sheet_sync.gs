// John & Ryan -> Google Sheet sync. Keeps two tabs up to date: "Prospects" and "Decision makers".
// Rows are matched by domain (and contact name); columns to the right of these are yours and are never touched.
const TOKEN = 'CHANGE_ME_TO_A_LONG_RANDOM_STRING';
const P_HEAD = ['Domain','Company','Vertical','Status','Fit','Meta ads (IN)','Scale signals','Why it fits','Hooks','Platform','Tools detected','Website','Found','Updated'];
const P_KEYS = ['domain','company','vertical','status','fit','ads','scale','why','hooks','platform','tools','website','found','updated'];
const C_HEAD = ['Domain','Company','Name','Title','LinkedIn','Email','Email status','Phone','Note','Source'];
const C_KEYS = ['domain','company','name','title','linkedin','email','email_status','phone','note','source'];

function tab_(name, head) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(name);
  if (!sh) sh = ss.insertSheet(name);
  if (sh.getLastRow() === 0 || sh.getRange(1,1).getValue() !== head[0]) {
    sh.getRange(1,1,1,head.length).setValues([head]).setFontWeight('bold').setBackground('#f3f3f3');
    sh.setFrozenRows(1);
  }
  return sh;
}

function upsert_(name, head, keys, items, keyFn) {
  if (!items || !items.length) return 0;
  const sh = tab_(name, head);
  const n = sh.getLastRow();
  const existing = n > 1 ? sh.getRange(2,1,n-1,keys.length).getValues() : [];
  const index = {};
  existing.forEach((row,i) => { const o={}; keys.forEach((k,j)=>o[k]=row[j]); index[keyFn(o)] = i+2; });
  const appends = [];
  items.forEach(it => {
    const k = keyFn(it); const vals = keys.map(x => { let v = it[x]; if (v === undefined || v === null) return ''; if (typeof v === 'string' && /^[=+\-@]/.test(v)) v = "'" + v; return v; });
    if (index[k]) {
      const cur = sh.getRange(index[k],1,1,keys.length).getValues()[0];
      // never blank out a value someone typed: keep the current cell when the new value is empty
      sh.getRange(index[k],1,1,keys.length).setValues([vals.map((v,j)=> v === '' ? cur[j] : v)]);
    } else { appends.push(vals); index[k] = -1; }
  });
  if (appends.length) sh.getRange(sh.getLastRow()+1,1,appends.length,keys.length).setValues(appends);
  return items.length;
}

function apply_(data) {
  const lock = LockService.getScriptLock(); lock.waitLock(30000);
  try {
    const a = upsert_('Prospects', P_HEAD, P_KEYS, data.prospects, o => String(o.domain).toLowerCase());
    const b = upsert_('Decision makers', C_HEAD, C_KEYS, data.contacts, o => (String(o.domain)+'|'+String(o.name)).toLowerCase());
    return {prospects:a, contacts:b};
  } finally { lock.releaseLock(); }
}

function doPost(e) {
  if (TOKEN.indexOf('CHANGE_ME') === 0) return ContentService.createTextOutput(JSON.stringify({ok:false,error:'set TOKEN first'}));
  const data = JSON.parse(e.postData.contents);
  if (data.token !== TOKEN) return ContentService.createTextOutput(JSON.stringify({ok:false,error:'bad token'}));
  const r = apply_(data);
  return ContentService.createTextOutput(JSON.stringify({ok:true, result:r})).setMimeType(ContentService.MimeType.JSON);
}

// Run once from the editor to check the script can write to this sheet.
function testWrite() { Logger.log(JSON.stringify(apply_({prospects:[], contacts:[]}))); }
