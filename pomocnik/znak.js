// Strona Aplikatora: daje jej znać, że pomocnik jest w tej przeglądarce, i na jej prośbę otwiera formularz zatwierdzonej oferty
if (document.querySelector('meta[name="aplikator"]') && !globalThis.aplZnak) {
  globalThis.aplZnak = true;
  chrome.runtime.sendMessage({ typ: "jestem" }).then(r => { if (r && r.wersja) document.documentElement.dataset.pomocnik = r.wersja; }).catch(() => {});
  document.addEventListener("aplikator-otworz", async e => {
    const { adres, oid } = JSON.parse(e.detail);
    let otwarta = null;
    try { otwarta = await chrome.runtime.sendMessage({ typ: "otworz", adres, oid }); } catch { delete document.documentElement.dataset.pomocnik; }     // dodatek wyłączony albo właśnie odświeżony
    if (otwarta !== true) document.dispatchEvent(new CustomEvent("aplikator-nie-otwarto", { detail: adres }));
  });
}
