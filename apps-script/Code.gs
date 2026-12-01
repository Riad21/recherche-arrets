/**
 * Journal des usages de la page « Recherche d'arrêts ».
 * À coller dans Extensions > Apps Script d'un Google Sheet, puis
 * Déployer > Nouveau déploiement > Application Web (exécuter en tant que : moi,
 * accès : tout le monde). L'URL obtenue va dans LOG_URL (index.html).
 */
const SHEET_NAME = "logs";
const HEADERS = [
  "recu_le", "horodatage_client", "evenement", "appareil_id", "session_id",
  "appareil", "systeme", "navigateur", "ecran", "langue", "ecran_accueil",
  "recherche", "mode", "nb_resultats", "approche",
  "arret", "commune", "code", "action", "version_donnees", "user_agent"
];

function doPost(e) {
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const sh = ss.getSheetByName(SHEET_NAME) || ss.insertSheet(SHEET_NAME);
    if (sh.getLastRow() === 0) {
      sh.appendRow(HEADERS);
      sh.setFrozenRows(1);
    }
    const data = JSON.parse(e.postData.contents);
    const events = Array.isArray(data) ? data.slice(0, 50) : [data];
    const rows = events.map(ev => [new Date()].concat(HEADERS.slice(1).map(h => clean(ev[h]))));
    sh.getRange(sh.getLastRow() + 1, 1, rows.length, HEADERS.length).setValues(rows);
    return ContentService.createTextOutput("ok");
  } catch (err) {
    return ContentService.createTextOutput("erreur");
  } finally {
    lock.releaseLock();
  }
}

// Coupe les valeurs trop longues et neutralise les formules (=, +, -, @).
function clean(v) {
  if (v === undefined || v === null) return "";
  v = String(v).slice(0, 300);
  return /^[=+\-@]/.test(v) ? "'" + v : v;
}
