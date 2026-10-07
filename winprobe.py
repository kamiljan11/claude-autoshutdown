"""Cienka warstwa nad WinAPI (ctypes) - zero zaleznosci zewnetrznych.

Daje trzy rzeczy potrzebne monitorowi:
  * probe_process(pid)   -> czy PID zyje, jaki exe, kiedy wystartowal, ile zjadl CPU
  * human_idle_seconds() -> ile sekund uzytkownik nie ruszal mysza/klawiatura
  * power_action(name)   -> wykonanie akcji zasilania

Narzedzie jest Windows-only (ctypes.wintypes). Same wywolania sa oslonione
IS_WINDOWS, zeby import nie wysadzal testow logiki.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any

from i18n import t

IS_WINDOWS = sys.platform == "win32"
# WinDLL / windll / *_last_error istnieja tylko w ctypes na Windows. Ten sam modul pod
# typem Any, zeby sprawdzanie typow na Linuksie (CI, laptop) nie zglaszalo ich jako bledow.
_win: Any = ctypes

# --- stale WinAPI -----------------------------------------------------------
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
FILETIME_PER_SECOND = 10_000_000  # FILETIME tyka co 100 ns
# procStart w rejestrze sesji to na Windows FILETIME - ta sama jednostka.
PROC_START_UNITS_PER_SECOND = FILETIME_PER_SECOND

if IS_WINDOWS:
    _kernel32 = _win.WinDLL("kernel32", use_last_error=True)
    _user32 = _win.WinDLL("user32", use_last_error=True)

    class _FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD),
                    ("dwHighDateTime", wintypes.DWORD)]

    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(_FILETIME), ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME), ctypes.POINTER(_FILETIME)]
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.GetTickCount64.restype = ctypes.c_ulonglong
    _user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]

    def _ft_to_int(ft: _FILETIME) -> int:
        return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


@dataclass(frozen=True)
class ProcInfo:
    """Migawka procesu. alive=False => reszta pol jest bez znaczenia."""
    pid: int
    alive: bool
    exe: str = ""
    created_filetime: int = 0
    cpu_100ns: int = 0  # kernel + user, narastajaco od startu procesu

    @property
    def name(self) -> str:
        return os.path.basename(self.exe)


DEAD = ProcInfo(pid=0, alive=False)


def probe_process(pid: int) -> ProcInfo:
    """Jedno otwarcie uchwytu -> nazwa exe, czas startu, zuzycie CPU.

    Uzywa PROCESS_QUERY_LIMITED_INFORMATION, wiec dziala bez podnoszenia
    uprawnien takze dla procesow innych sesji tego samego uzytkownika.
    """
    if not IS_WINDOWS or pid <= 0:
        return ProcInfo(pid=pid, alive=False)

    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ProcInfo(pid=pid, alive=False)
    try:
        creation, exited, kernel, user = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()
        if not _kernel32.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exited),
                                         ctypes.byref(kernel), ctypes.byref(user)):
            return ProcInfo(pid=pid, alive=False)

        buf_len = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        exe = buf.value if _kernel32.QueryFullProcessImageNameW(
            handle, 0, buf, ctypes.byref(buf_len)) else ""

        return ProcInfo(
            pid=pid,
            alive=True,
            exe=exe,
            created_filetime=_ft_to_int(creation),
            cpu_100ns=_ft_to_int(kernel) + _ft_to_int(user),
        )
    except OSError:
        # Proces zniknal miedzy OpenProcess a odczytem - traktujemy jak martwy.
        return ProcInfo(pid=pid, alive=False)
    finally:
        _kernel32.CloseHandle(handle)


def user_away() -> bool:
    """Na Windows brak sygnalu klapy/blokady - zawsze False (zachowanie jak dotad)."""
    return False


def human_idle_seconds() -> float:
    """Ile sekund od ostatniego ruchu myszy / klawisza. -1 gdy nieznane."""
    if not IS_WINDOWS:
        return -1.0
    info = _LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
    if not _user32.GetLastInputInfo(ctypes.byref(info)):
        return -1.0
    # GetTickCount64 nie przekreca sie po 49 dniach, dwTime (32-bit) juz tak.
    ticks = _kernel32.GetTickCount64()
    delta_ms = (ticks - info.dwTime) & 0xFFFFFFFF
    return delta_ms / 1000.0


# --- akcje zasilania --------------------------------------------------------
@dataclass(frozen=True)
class PowerAction:
    """Opis akcji zasilania.

    wait_for_exit=False dla uspienia: rundll32 nie wraca, dopoki komputer sie nie
    obudzi, wiec czekanie na jego zakonczenie zawiesiloby program.
    """
    key: str
    label_key: str
    args: list[str] | None
    wait_for_exit: bool = True
    needs_privilege: bool = True

    @property
    def label(self) -> str:
        return t(self.label_key)


# /f = zamknij aplikacje bez pytania. Bez tego Windows potrafi pokazac ekran
# "Ta aplikacja uniemozliwia zamkniecie" i CZEKAC na klikniecie - czyli dokladnie
# to, czego ma nie byc, gdy komputer ma zgasnac sam po nocy.
POWER_ACTIONS: dict[str, PowerAction] = {
    "shutdown": PowerAction("shutdown", "action.shutdown", ["shutdown", "/s", "/t", "0", "/f"]),
    "hibernate": PowerAction("hibernate", "action.hibernate", ["shutdown", "/h"]),
    "sleep": PowerAction("sleep", "action.sleep",
                         ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
                         wait_for_exit=False),
    "lock": PowerAction("lock", "action.lock",
                        ["rundll32.exe", "user32.dll,LockWorkStation"],
                        needs_privilege=False),
    "nothing": PowerAction("nothing", "action.nothing", None,
                           needs_privilege=False),
}

# Wariant bez wymuszania - do wyboru przez uzytkownika, gdy woli ryzyko okienka
# blokujacego niz ryzyko utraty niezapisanej pracy.
_SHUTDOWN_POLITE = ["shutdown", "/s", "/t", "0"]

ACTION_TIMEOUT_SECONDS = 25


def power_action(name: str, force: bool = True) -> tuple[bool, str]:
    """Wykonuje akcje zasilania. Zwraca (czy sie powiodlo, opis dla logu).

    Kod wyjscia jest SPRAWDZANY: shutdown.exe potrafi odrzucic komende i wyjsc z
    kodem 1 (np. zla skladnia), a program bez tej kontroli zameldowalby sukces
    i zostawil komputer wlaczony na cala noc.
    """
    action = POWER_ACTIONS.get(name)
    if action is None:
        return False, t("power.unknown_action", name=name)
    if action.args is None:
        return True, t("power.nothing_done", label=action.label)
    if not IS_WINDOWS:
        return False, t("power.skipped_non_windows", label=action.label)

    args = list(action.args)
    if name == "shutdown" and not force:
        args = list(_SHUTDOWN_POLITE)

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    printable = " ".join(args)
    if name == "sleep":
        # rundll32 przekazuje argumenty jako NAPIS, a SetSuspendState oczekuje trzech
        # BOOLEAN - "0,1,0" bylo ignorowane. Wolamy API wprost: Hibernate=FALSE,
        # ForceCritical=FALSE, DisableWakeEvent=FALSE. Funkcja wraca dopiero po
        # wybudzeniu, wiec leci w osobnym watku, zeby nie zawiesic GUI.
        def _suspend() -> None:
            try:
                _win.windll.powrprof.SetSuspendState(0, 0, 0)
            except (AttributeError, OSError):
                pass

        threading.Thread(target=_suspend, name="suspend", daemon=True).start()
        return True, t("power.sent", label=action.label, cmd="SetSuspendState(0,0,0)")
    if not action.wait_for_exit:
        subprocess.Popen(args, creationflags=flags)
        return True, t("power.sent", label=action.label, cmd=printable)
    try:
        done = subprocess.run(args, capture_output=True, text=True, check=False,
                              encoding="utf-8", errors="replace",
                              timeout=ACTION_TIMEOUT_SECONDS, creationflags=flags)
    except subprocess.TimeoutExpired:
        # subprocess.run po timeoucie ZABIJA dziecko. shutdown.exe normalnie
        # wraca w ulamku sekundy - jesli wisi 25 s, cos jest nie tak, a my
        # wlasnie je ubilismy. To porazka, nie "trwa dluzej niz zwykle".
        return False, t("power.timeout", label=action.label, cmd=printable,
                        seconds=ACTION_TIMEOUT_SECONDS)
    except OSError as exc:
        return False, t("power.cannot_start", label=action.label, error=exc)

    if done.returncode == 0:
        return True, t("power.done", label=action.label, cmd=printable)
    detail = (done.stderr or done.stdout or "").strip().splitlines()
    reason = detail[0] if detail else "bez komunikatu"
    return False, t("power.failed", label=action.label, code=done.returncode,
                    reason=reason, cmd=printable)


def cancel_pending_shutdown() -> None:
    """Anuluje zaplanowane `shutdown /s /t N` (gdy ktos ustawi opoznienie)."""
    if IS_WINDOWS:
        subprocess.run(["shutdown", "/a"], capture_output=True, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


# --- weryfikacja uprawnien (zero ryzyka - nic nie wylacza) -------------------
_SE_PRIVILEGE_ENABLED = 0x2
_TOKEN_ADJUST_PRIVILEGES = 0x20
_TOKEN_QUERY = 0x8


def shutdown_capability(action: str = "shutdown") -> tuple[bool, str]:
    """Czy proces MOZE wylaczyc komputer. Probuje wlaczyc SeShutdownPrivilege.

    To dokladnie ten przywilej, ktorego wymaga ExitWindowsEx / shutdown.exe.
    Wlaczenie przywileju w wlasnym tokenie NIE inicjuje zadnego zamkniecia,
    wiec sprawdzenie mozna robic przy kazdym starcie programu. `action` jest
    ignorowane - na Windows ten sam przywilej obejmuje wszystkie akcje.
    """
    del action
    if not IS_WINDOWS:
        return False, t("priv.non_windows")

    class _LUID(ctypes.Structure):
        _fields_ = [("Low", wintypes.DWORD), ("High", wintypes.LONG)]

    class _LUID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", _LUID), ("Attributes", wintypes.DWORD)]

    class _TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [("PrivilegeCount", wintypes.DWORD),
                    ("Privileges", _LUID_AND_ATTRIBUTES * 1)]

    advapi32 = _win.WinDLL("advapi32", use_last_error=True)
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]

    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
            _kernel32.GetCurrentProcess(),
            _TOKEN_ADJUST_PRIVILEGES | _TOKEN_QUERY, ctypes.byref(token)):
        return False, t("priv.no_token")
    try:
        luid = _LUID()
        if not advapi32.LookupPrivilegeValueW(None, "SeShutdownPrivilege",
                                              ctypes.byref(luid)):
            return False, t("priv.missing")

        privileges = _TOKEN_PRIVILEGES(
            1, (_LUID_AND_ATTRIBUTES * 1)(
                _LUID_AND_ATTRIBUTES(luid, _SE_PRIVILEGE_ENABLED)))
        _win.set_last_error(0)
        ok = advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(privileges),
                                            0, None, None)
        err = _win.get_last_error()
        if ok and err == 0:
            return True, t("priv.enabled")
        if err == 1300:  # ERROR_NOT_ALL_ASSIGNED
            return False, t("priv.not_assigned")
        return False, t("priv.adjust_error", code=err)
    finally:
        _kernel32.CloseHandle(token)


def available_sleep_states() -> str:
    """Skrot z `powercfg /a` - ktore stany uspienia system faktycznie wspiera."""
    if not IS_WINDOWS:
        return ""
    try:
        out = subprocess.run(["powercfg", "/a"], capture_output=True, text=True,
                             timeout=10, check=False, encoding="utf-8", errors="replace",
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ""
    supported: list[str] = []
    for line in out.stdout.splitlines():
        stripped = line.strip()
        # Naglowek "...are NOT available on this system:" konczy sie dwukropkiem.
        # Sprawdzamy go PRZED pominieciem naglowkow - inaczej break nigdy nie
        # zachodzi i lista "wspieranych" zawiera stany, ktorych system nie ma.
        if "not available" in stripped.lower() or "niedostep" in stripped.lower():
            break
        if not stripped or stripped.endswith(":"):
            continue
        supported.append(stripped)
    return ", ".join(supported[:4])


# --- lista procesow (tasklist) -------------------------------------------------
def _tasklist(args: list[str]) -> str | None:
    try:
        return subprocess.run(
            ["tasklist", *args, "/fo", "csv", "/nh"],
            capture_output=True, text=True, timeout=15, check=False,
            encoding="utf-8", errors="replace",  # akcentowana nazwa procesu != crash
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def process_names() -> set[str] | None:
    """Nazwy wszystkich procesow (male litery). None = tasklist zawiodl."""
    if not IS_WINDOWS:
        return None
    out = _tasklist([])
    if out is None:
        return None
    names = {line.split('","')[0].lstrip('"').lower()
             for line in out.splitlines() if line.strip()}
    return names or None  # tasklist odpowiedzial pustka - to awaria, nie "czysto"


def claude_code_pids() -> list[int]:
    """PID-y procesow sesji Claude Code wedlug systemu."""
    if not IS_WINDOWS:
        return []
    out = _tasklist(["/fi", "IMAGENAME eq claude.exe"])
    found: list[int] = []
    for line in (out or "").splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) < 2 or not parts[0].lower().startswith("claude"):
            continue
        try:
            pid = int(parts[1])
        except ValueError:
            continue
        # Sama nazwa claude.exe nie wystarczy: aplikacja desktopowa uruchamia
        # kilkanascie procesow pomocniczych (renderer, gpu, crashpad) o tej samej
        # nazwie. Sesja Claude Code to binarka spod claude-code\<wersja>\ i tylko
        # ona sie liczy. Zmierzone: 26 procesow claude.exe, z czego sesji 6.
        exe = probe_process(pid).exe.lower().replace("/", "\\")
        if "claude-code\\" in exe:
            found.append(pid)
    return sorted(found)


def boot_id() -> str:
    """Na Windows czas startu procesu to bezwzgledny FILETIME - kolizja miedzy
    restartami jest niemozliwa, wiec identyfikator bootu nie jest potrzebny."""
    return ""
