"""Chrome, który po zamknięciu okna został w tle i trzyma profil aplikacji, np. przez dodatek ze zgodą na pracę w tle."""
import ctypes
import subprocess
import threading

import pytest

from app import okna_windows
from app.pobieranie import BLOKADA_PROFILU
from app.submit import formularz


class Funkcja:
    def __init__(self, f):
        self.f = f

    def __call__(self, *a):
        return self.f(*a)


class User32:
    """Windows w miniaturze. Okna: numer -> (klasa, tytuł, proces, widoczne, rozmiar, czy okno wiadomości)."""

    def __init__(self, okna):
        def rozmiar(h, r):
            r._obj.left, r._obj.top, r._obj.right, r._obj.bottom = 10, 10, 10 + okna[h][4], 10 + okna[h][4]
            return True

        def czyj(h, p):
            p._obj.value = okna[h][2]
            return 1

        def wylicz(f, _):
            for h, o in okna.items():
                if not o[5] and not f(h, 0):
                    return False
            return True
        self.FindWindowExW = Funkcja(lambda rodzic, _, klasa, tytul: next((h for h, o in okna.items() if rodzic.value == 2 ** 64 - 3 and o[5] and o[0] == klasa and o[1] == tytul), None))
        self.GetWindowThreadProcessId, self.IsWindowVisible = Funkcja(czyj), Funkcja(lambda h: okna[h][3])
        self.GetWindowRect, self.EnumWindows = Funkcja(rozmiar), Funkcja(wylicz)


@pytest.fixture
def windows(monkeypatch):
    okna = {}
    monkeypatch.setattr(okna_windows.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda n: User32(okna), raising=False)
    monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
    monkeypatch.setattr(okna_windows, "_lista", {})
    return okna


def test_rozpoznaje_tylko_proces_z_profilem_aplikacji(cfg, windows, monkeypatch):
    monkeypatch.setattr(okna_windows, "_z_listy_procesow", lambda p: None)
    windows.update({11: ("Chrome_MessageWindow", r"C:\Users\jan\AppData\Local\Google\Chrome\User Data", 500, False, 0, True),
                    12: ("Chrome_WidgetWin_1", "Zwykły Chrome", 500, True, 800, False)})
    assert okna_windows.proces(cfg.profil_dir) is None                       # działa tylko Twoja zwykła przeglądarka
    windows.update({21: ("Chrome_MessageWindow", str(cfg.profil_dir), 700, False, 0, True), 22: ("Chrome_StatusTrayWindow", "", 700, False, 0, False),
                    23: ("Chrome_WidgetWin_0", "", 700, True, 0, False), 24: ("Chrome_WidgetWin_1", "Pracuj.pl", 700, True, 300, False)})
    assert okna_windows.proces(cfg.profil_dir) == 700 and okna_windows.ma_okno(700)
    del windows[24]
    assert okna_windows.proces(cfg.profil_dir) == 700 and not okna_windows.ma_okno(700) and okna_windows.ma_okno(500)


def test_zapasowo_pyta_system_o_liste_procesow(cfg, windows, monkeypatch):
    pytania = []

    def run(p, **kw):
        pytania.append((p, kw))
        return subprocess.CompletedProcess(p, 0, "4321\r\n", "")
    monkeypatch.setattr(okna_windows.subprocess, "run", run)
    assert okna_windows.proces(cfg.profil_dir) == 4321 and okna_windows.proces(cfg.profil_dir) == 4321
    [(p, kw)] = pytania                                                      # drugi raz z pamięci
    assert p[0] == "powershell" and kw["env"]["APLIKATOR_PROFIL"] == str(cfg.profil_dir) and "--type=" in p[-1] and '"' not in p[-1]


def test_gdy_nie_wiadomo_niczego_nie_konczy(cfg, windows, monkeypatch):
    def nie_ma(*a, **kw):
        raise FileNotFoundError("taskkill")
    monkeypatch.setattr(okna_windows.subprocess, "run", nie_ma)
    monkeypatch.setattr(okna_windows, "_user32", nie_ma)
    assert okna_windows.proces(cfg.profil_dir) is None and okna_windows.ma_okno(1) is True and okna_windows.zakoncz(1) is False
    monkeypatch.setattr(okna_windows.sys, "platform", "linux")
    assert okna_windows.proces(cfg.profil_dir) is None


class Komputer:
    """Zegar i Chrome, które da się przewijać. okno: przedziały, w których je widać."""

    def __init__(self, monkeypatch, okno, zakonczy=True):
        self.t, self.dziala, self.okno, self.zakonczy, self.konczone, self.stany = 0.0, True, okno, zakonczy, [], []
        monkeypatch.setattr(formularz, "time", self)
        monkeypatch.setattr(formularz, "profil_zajety", lambda c: self.dziala)
        monkeypatch.setattr(okna_windows, "proces", lambda p: 700 if self.dziala else None)
        monkeypatch.setattr(okna_windows, "ma_okno", lambda pid: any(a <= self.t < b for a, b in self.okno))
        monkeypatch.setattr(okna_windows, "zakoncz", self.koncz)

    def monotonic(self):
        return self.t

    def koncz(self, pid):
        self.konczone.append(self.t)
        self.dziala = not self.zakonczy
        return self.zakonczy

    def sleep(self, s):
        self.stany.append((self.t, formularz.stan_okna(None)))
        self.t += s
        if self.t > 400:
            self.dziala = False


def test_konczy_chrome_dopiero_gdy_nie_ma_okna(cfg, monkeypatch):
    k = Komputer(monkeypatch, [(0, 50)])
    assert formularz.dopilnuj_starego_okna(cfg) is True
    assert k.konczone == [85.0]                                              # 50 s okna i 35 s na zapisanie sesji na dysku
    assert {s for t, s in k.stany if t < 50} == {"otwarte"} and {s for t, s in k.stany if 50 <= t < 85} == {"w_tle"}
    assert not formularz.OKNO["otwarte"] and not formularz.OKNO["w_tle"] and not BLOKADA_PROFILU.locked()


def test_chrome_z_tla_po_restarcie_znika_sam(cfg, monkeypatch):
    k = Komputer(monkeypatch, [])
    assert formularz.dopilnuj_starego_okna(cfg) is True and k.konczone == [35.0]
    k.dziala = False
    assert formularz.dopilnuj_starego_okna(cfg) is False and k.konczone == [35.0]


def test_powolny_start_okna_logowania_to_nie_chrome_w_tle(cfg, monkeypatch):
    k = Komputer(monkeypatch, [(45, 60)])
    monkeypatch.setattr(formularz, "program_przegladarki", lambda: "chrome.exe")
    monkeypatch.setattr(formularz.subprocess, "Popen", lambda p: type("P", (), {"poll": lambda s: None if k.dziala else 0})())
    formularz.otworz_okno(cfg, "https://pl.jooble.org/")
    assert k.konczone == [95.0] and "w_tle" not in {s for t, s in k.stany if t < 60}


def test_gdy_nie_da_sie_zakonczyc_mowi_jak_zrobic_to_samemu(cfg, monkeypatch):
    k = Komputer(monkeypatch, [], zakonczy=False)
    formularz.dopilnuj_starego_okna(cfg)
    assert k.konczone[0] == 35.0 and k.konczone[1] - k.konczone[0] == 95.0
    assert {s for t, s in k.stany if 35 <= t < 95} == {"otwarte"}             # baner z podpowiedzią o Menedżerze zadań
    assert "Ctrl+Shift+Esc" in formularz.OTWARTE_OKNO


def test_wyslij_czeka_az_chrome_z_tla_zniknie(cfg, monkeypatch):
    """Kliknięcie w czasie sprzątania nie jest odrzucane: wysyłka rusza, gdy tylko profil się zwolni."""
    kroki, wyniki = [], []
    monkeypatch.setitem(formularz.OKNO, "otwarte", True)
    monkeypatch.setitem(formularz.OKNO, "w_tle", True)

    def kontekst(*a, **kw):
        kroki.append("okno formularza")
        raise RuntimeError("koniec próby")
    monkeypatch.setattr(formularz, "otworz_kontekst", kontekst)
    BLOKADA_PROFILU.acquire()
    threading.Timer(0.5, lambda: (kroki.append("zwolniony"), BLOKADA_PROFILU.release())).start()
    formularz.wyslij_formularzem(cfg, "https://www.pracuj.pl/x", None, None, auto=True, przed_wyslaniem=lambda: None, po_wyniku=wyniki.append)
    assert kroki == ["zwolniony", "okno formularza"] and [w.stan for w in wyniki] == ["blad"] and not BLOKADA_PROFILU.locked()
