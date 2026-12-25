// Łączy formularz w Twojej przeglądarce z Aplikatorem na tym komputerze. Z żadnym innym adresem się nie łączy.
const APLIKATOR = "http://127.0.0.1:8765/api/pomocnik/";
const WERSJA = chrome.runtime.getManifest().version;

async function pytaj(co, dane) {
  let r;
  try { r = await fetch(APLIKATOR + co, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(dane) }); }
  catch { throw new Error("Aplikator nie działa. Uruchom start.bat"); }
  const t = await r.json().catch(() => null);
  if (!r.ok) throw new Error((t && t.blad) || "Aplikator odpowiedział błędem " + r.status);
  return t;
}

// Która karta wypełnia którą ofertę. Pamięć znika po zamknięciu przeglądarki
const klucz = id => "karta" + id;
const karta = async id => (await chrome.storage.session.get(klucz(id)))[klucz(id)] || null;
const zapisz = (id, dane) => chrome.storage.session.set({ [klucz(id)]: dane });
const nowaKarta = (oid, reczna) => ({ oid, reczna, twoje: [], wypelniona: false, proby: 0, cvWgrane: false, cvDodane: false });

// Wczytuje z dysku nową wersję dodatku. Najwyżej raz na 10 minut: dodatek dodany z innego folderu i tak zostałby przy swojej
async function odswiez(nowa) {
  const { proba } = await chrome.storage.local.get("proba");
  if (proba && proba.nowa === nowa && Date.now() - proba.czas < 600000) return;
  await chrome.storage.local.set({ proba: { nowa, czas: Date.now() } });
  setTimeout(() => chrome.runtime.reload(), 200);
}

async function obsluz(w, nadawca) {
  if (w.typ === "jestem") {                                   // strona Aplikatora: przy okazji wczytuje nową wersję dodatku z dysku
    const r = await pytaj("jestem", { wersja: WERSJA });
    if (r.wersja !== WERSJA) await odswiez(r.wersja);
    return { wersja: WERSJA };
  }
  if (w.typ === "otworz") {                                   // „Wyślij” w Aplikatorze: ta karta należy do tej oferty, także po przekierowaniu na inny portal
    if (new URL(nadawca.url).origin !== new URL(APLIKATOR).origin || !/^https?:/.test(w.adres)) return null;
    const t = await chrome.tabs.create({ url: w.adres, openerTabId: nadawca.tab.id, index: nadawca.tab.index + 1 });
    await zapisz(t.id, nowaKarta(w.oid, false));
    return true;
  }
  const id = nadawca.tab.id;
  let k = await karta(id);
  if (w.typ === "zadanie") {
    const rodzic = !k && nadawca.tab.openerTabId ? await karta(nadawca.tab.openerTabId) : null;      // formularz otwarty z karty z ofertą
    const z = await pytaj("zadanie", { adres: w.adres, oid: (k || rodzic || {}).oid || null, reczna: !!(k && k.reczna), wersja: WERSJA }).catch(() => null);
    if (!z) return null;
    if (!k || k.oid !== z.oid) k = nowaKarta(z.oid, false);
    await zapisz(id, k);
    return { ...z, ...k };
  }
  if (!k) return null;
  if (w.typ === "stan") { await zapisz(id, { ...k, ...w.stan }); return true; }
  if (w.typ === "plan") return pytaj("plan", { oid: k.oid, adres: w.adres, pola: w.pola, przyciski: w.przyciski, konto: w.konto, cv: w.cv || "" });
  if (w.typ === "plik") return pytaj("plik", { oid: k.oid });
  if (w.typ === "wyslana") {
    const r = await pytaj("wyslana", { oid: k.oid, dowod: w.dowod });
    await chrome.storage.session.remove(klucz(id));
    return r;
  }
  if (w.typ === "klik") {                                     // odnośniki „javascript:” działają tylko od strony samej witryny
    await chrome.scripting.executeScript({ target: { tabId: id, frameIds: [nadawca.frameId] }, world: "MAIN", args: [w.nr],
      func: n => {
        const szukaj = k => { let w = k.querySelector(`[data-apl-klik="${n}"]`); for (const x of w ? [] : k.querySelectorAll("*")) if (x.shadowRoot && (w = szukaj(x.shadowRoot))) break; return w; };
        const e = szukaj(document); if (e) e.click();
      } });
    return true;
  }
  return null;
}
chrome.runtime.onMessage.addListener((w, nadawca, odpowiedz) => {
  obsluz(w, nadawca).then(odpowiedz, e => odpowiedz({ blad: e.message }));
  return true;
});

// Strony firm: pomocnik działa tylko tam, gdzie klikniesz jego ikonę
const uruchom = id => chrome.scripting.executeScript({ target: { tabId: id, allFrames: true }, files: ["strona.js", "pomocnik.js"] });
function pokazKomunikat(t) {
  const d = document.createElement("div");
  d.textContent = "Aplikator: " + t;
  d.style.cssText = "all:initial;position:fixed;right:16px;bottom:16px;z-index:2147483647;max-width:320px;padding:14px 16px;border-radius:8px;background:#16202b;color:#fff;font:14px/1.45 'Segoe UI',system-ui,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35)";
  document.documentElement.append(d);
  setTimeout(() => d.remove(), 9000);
}
chrome.action.onClicked.addListener(async tab => {
  try {
    const byla = await karta(tab.id);
    const z = await pytaj("zadanie", { adres: tab.url || "", oid: byla ? byla.oid : null, reczna: true, wersja: WERSJA });
    if (!z) throw new Error("kliknij najpierw „Wyślij” przy ofercie w aplikacji, a potem wróć do tej karty");
    await zapisz(tab.id, nowaKarta(z.oid, true));
    await uruchom(tab.id);
  } catch (e) {
    chrome.scripting.executeScript({ target: { tabId: tab.id }, func: pokazKomunikat, args: [e.message] }).catch(() => {});
  }
});
chrome.tabs.onUpdated.addListener(async (id, zmiana) => {
  if (zmiana.status !== "complete") return;
  const k = await karta(id);
  if (k && k.reczna) uruchom(id).catch(() => {});             // następna strona formularza w tej samej witrynie
});
chrome.tabs.onRemoved.addListener(id => chrome.storage.session.remove(klucz(id)));
chrome.runtime.onInstalled.addListener(async () => {
  for (const t of await chrome.tabs.query({ url: "http://127.0.0.1/*" })) chrome.scripting.executeScript({ target: { tabId: t.id }, files: ["znak.js"] }).catch(() => {});
});
