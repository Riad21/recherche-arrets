/**
 * Journal des usages de la page « Recherche d'arrêts ».
 * 1. script.google.com > Nouveau projet > coller ce code > Enregistrer
 * 2. Déployer > Nouveau déploiement > type « Application Web »
 *    Exécuter en tant que : moi — Qui a accès : tout le monde > Déployer > Autoriser
 * 3. L'URL obtenue (…/exec) va dans LOG_URL (index.html).
 * Le Google Sheet « Journal recherche arrêts » est créé dans ton Drive au premier événement
 * (ou utilise la feuille à laquelle le script est rattaché).
 */
const SHEET_NAME = "logs";
const HEADERS = [
  "recu_le", "horodatage_client", "evenement", "appareil_id", "session_id",
  "appareil", "systeme", "navigateur", "ecran", "langue", "ecran_accueil",
  "recherche", "mode", "nb_resultats", "approche",
  "arret", "commune", "code", "action", "version_donnees", "user_agent",
  "version_app", "hors_ligne"
];

function doPost(e) {
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const ss = getSpreadsheet_();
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

function getSpreadsheet_() {
  const bound = SpreadsheetApp.getActiveSpreadsheet();
  if (bound) return bound;
  const props = PropertiesService.getScriptProperties();
  const id = props.getProperty("SHEET_ID");
  if (id) return SpreadsheetApp.openById(id);
  const ss = SpreadsheetApp.create("Journal recherche arrêts");
  props.setProperty("SHEET_ID", ss.getId());
  return ss;
}

// Lancer une fois depuis l'éditeur (▶ Exécuter) : crée le Google Sheet et affiche son lien.
function setup() {
  const ss = getSpreadsheet_();
  Logger.log(ss.getUrl());
}

// Coupe les valeurs trop longues et neutralise les formules (=, +, -, @).
function clean(v) {
  if (v === undefined || v === null) return "";
  v = String(v).slice(0, 300);
  return /^[=+\-@]/.test(v) ? "'" + v : v;
}
