"""Train the beat model and the tension model one after the other, without internet, with the training library on D: (or on a USB drive).

  train_offline.cmd                 # double-click: starts, or carries on where it stopped
  python train_offline.py --quick       # a short trial of the whole chain
  python train_offline.py --test-drive  # try the drive watchdog's remount, without training

The songs are read from the drive into memory at the start of each model. Checkpoints go to RUN on C:, and the finished models are
copied to the drive. The watchdog reads from the drive every 15 seconds. When it stops answering it asks drive_remount.ps1
(running as administrator) to restart that drive's USB adapter and mount it again. See TRAIN_OFFLINE.md.
"""
import ctypes
import json
import mmap
import msvcrt
import os
import re
import shutil
import string
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
QUICK = "--quick" in sys.argv
RUN = os.environ.get("LJ_RUN", "C:/Users/Anhad/Documents-Unsynced/LEDJacket_music_data/training_runs") + ("/trial" if QUICK else "")
FAKE = os.path.join(RUN, "pretend_drive_is_gone")  # tests only: while this file exists the drive counts as gone
MARK = "LEDJacket_music/library_id.txt"
PLACES = [d + f for d in "D" + string.ascii_uppercase.replace("D", "") for f in (":/LEDJacket_Data/", ":/")]  # D: first
JOBS = [
    ("beat_v4", "Beat detector", "beat_train.py", ["beat_data"],
     ["--steps", "2000" if QUICK else "20000", "--lr", "5e-4"], 2000 if QUICK else 20000, r"^step (\d+)"),
    ("tension_v11", "Tension and release", "tension_train.py", ["tension_data", "tension_data_eng"],
     ["--epochs", "6" if QUICK else "90", "--hidden", "192", "--skip", "ec_", "--data", "tension_data,tension_data_eng"],
     6 if QUICK else 90, r'"ep": (\d+)'),
]


def say(*a):
    print(time.strftime("  %H:%M "), *a, flush=True)


class Power(ctypes.Structure):
    _fields_ = [("ac", ctypes.c_byte), ("flag", ctypes.c_byte), ("pct", ctypes.c_ubyte), ("sys", ctypes.c_byte),
                ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]


def power():
    p = Power()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p))
    return p.ac == 1, p.pct


def read_direct(path):
    """Read a file's first block from the device itself, past Windows' cache."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    h = k.CreateFileW(path, 0x80000000, 7, None, 3, 0x20000000, None)  # GENERIC_READ, share all, OPEN_EXISTING, NO_BUFFERING
    if h == ctypes.c_void_p(-1).value:
        return False
    buf, n = mmap.mmap(-1, 4096), ctypes.c_ulong(0)  # page-aligned, as NO_BUFFERING needs
    ok = k.ReadFile(ctypes.c_void_p(h), (ctypes.c_char * 4096).from_buffer(buf), 4096, ctypes.byref(n), None)
    k.CloseHandle(ctypes.c_void_p(h))
    return bool(ok) and n.value > 0


class Drive(threading.Thread):
    """Checks the drive and has it remounted when it stops answering."""

    def __init__(self):
        super().__init__(daemon=True)
        self.root = None
        self.ok = threading.Event()
        self.helper = False
        self.lost = 0

    def find(self):
        if os.environ.get("LJ_TRAIN_DATA"):  # a copy of the training data on another disk
            r = os.environ["LJ_TRAIN_DATA"]
            return r if os.path.exists(r + "/library_id.txt") else None
        for d in PLACES:
            if os.path.exists(d + MARK):
                return d + "LEDJacket_music"
        return None

    def answers(self, wait=12):
        """True when the drive delivers data within `wait` seconds. A read that hangs is left behind in its own thread."""
        got = []

        def look():
            try:
                r = None if os.path.exists(FAKE) else self.find()
                if r and read_direct(r + "/library_id.txt"):
                    got.append(r)
            except OSError:
                pass
        t = threading.Thread(target=look, daemon=True)
        t.start()
        t.join(wait)
        if got:
            self.root = got[0]
        return bool(got)

    def start_helper(self):
        ps = ("$p=Get-Partition -DriveLetter %s; $d=$p|Get-Disk; $i=(Get-CimInstance Win32_DiskDrive|? Index -eq $d.Number).PNPDeviceID;"
              "$u=(Get-PnpDeviceProperty -InstanceId $i -KeyName DEVPKEY_Device_Parent).Data;"
              "@{bus=[string]$d.BusType;usb=$u;vol=(Get-Volume -DriveLetter %s).UniqueId}|ConvertTo-Json" % (self.root[0], self.root[0]))
        try:
            r = json.loads(subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60).stdout)
        except (ValueError, subprocess.SubprocessError):
            r = {}
        if r.get("bus") != "USB" or not str(r.get("usb", "")).startswith("USB\\"):
            print("The drive's USB adapter was not recognised, so it can't be remounted automatically.")
            return
        for f in ("remount.request", "remount.log"):
            if os.path.exists(os.path.join(RUN, f)):
                os.remove(os.path.join(RUN, f))
        print("Windows now asks for permission: the drive watchdog needs it to restart the drive. Click Yes.", flush=True)
        args = ('-NoProfile -ExecutionPolicy Bypass -File "%s" -Folder "%s" -ParentPid %d -UsbId "%s" -Volume "%s" -Letter %s'
                % (os.path.join(HERE, "drive_remount.ps1"), os.path.abspath(RUN), os.getpid(), r["usb"], r["vol"].rstrip("\\"), self.root[0]))  # a \ before the quote would swallow it
        started = ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe", args, None, 0) > 32
        for _ in range(40 if started else 0):
            if os.path.exists(os.path.join(RUN, "remount.log")):
                self.helper = True
                break
            time.sleep(0.5)
        print("Drive watchdog: on." if self.helper else
              "Drive watchdog: it can warn you, but not remount the drive, because permission was not given.", flush=True)

    def remount(self, n):
        if self.helper:
            with open(os.path.join(RUN, "remount.tmp"), "w") as f:
                f.write(str(n))
            os.replace(os.path.join(RUN, "remount.tmp"), os.path.join(RUN, "remount.request"))

    def run(self):
        bad = 0
        while True:
            if self.answers():
                bad = 0
                self.ok.set()
                time.sleep(15)
                continue
            bad += 1
            if bad < 3:
                time.sleep(3)
                continue
            self.ok.clear()
            self.lost += 1
            say("THE DRIVE STOPPED RESPONDING." + (" Trying to bring it back ..." if self.helper else ""))
            n = 0
            while not self.answers():
                n += 1
                if n <= 5:
                    self.remount(n)
                if n == (3 if self.helper else 1):
                    say("Please unplug the drive, wait 10 seconds and plug it in again, in another port if you can.")
                    say("If Windows offers to format it, say no.")
                time.sleep(20 if n <= 5 else 10)
            say("The drive is back" + (" after %d tries." % n if n else "."))
            bad = 0
            self.ok.set()


def clock(s):
    return "%d h %02d min" % (s // 3600, s % 3600 // 60) if s >= 3600 else "%d min" % max(1, round(s / 60))


def count(root, dirs):
    return sum(e.name.endswith(".npz") for d in dirs for e in os.scandir(os.path.join(root, "training", d)))


def attempt(job, drive):
    """One start of a trainer. Returns its exit code, or "drive" when it was stopped because the drive went away."""
    name, label, script, dirs, args, total, pat = job
    out = os.path.join(RUN, "models", name)
    try:
        n = count(drive.root, dirs)
    except OSError:
        return "drive"
    env = dict(os.environ, LJ_DATA=drive.root, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    say(f"{label}: loading {n} songs, a few minutes without any message ...")
    lost0, first, tail, state = drive.lost, None, [], {"loaded": False, "killed": False}
    with open(os.path.join(RUN, name + ".log"), "a", encoding="utf-8") as log:
        log.write(time.strftime("\n--- started %Y-%m-%d %H:%M:%S\n"))
        p = subprocess.Popen([sys.executable, "-u", os.path.join(HERE, script), "--out", out, "--resume", "--expect", str(n)] + args,
                             env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                             errors="replace", creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)

        def guard():
            # Until the songs are in memory a lost drive means starting the load again. After that, training goes on without it.
            told = False
            while p.poll() is None:
                if not drive.ok.is_set():
                    if not state["loaded"]:
                        state["killed"] = True
                        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
                        return
                    if not told:
                        say("Training goes on meanwhile: the songs are already in memory.")
                    told = True
                else:
                    told = False
                time.sleep(1)
        threading.Thread(target=guard, daemon=True).start()
        for line in p.stdout:
            log.write(line)
            log.flush()
            tail = (tail + [line.rstrip()])[-8:]
            if "params" in line and not state["loaded"]:
                state["loaded"] = True
                say(f"{label}: songs loaded, training.")
            if "carrying on from" in line:
                say(line.strip())
            m = re.search(pat, line)
            if not m or line.startswith("best"):
                continue
            k = int(m.group(1)) + (0 if script.startswith("beat") else 1)
            now = time.time()
            first = first or (k, now)
            left = ", about %s left" % clock((now - first[1]) / (k - first[0]) * (total - k)) if first[0] < k < total else ""
            ac, pct = power()
            say(f"{label} {100 * k // total}%{left}" + ("" if ac else f"   ON BATTERY, {pct}%"))
        code = p.wait()
    if state["killed"] or (code and not state["loaded"] and (drive.lost > lost0 or not drive.answers())):
        return "drive"
    if code:
        say(f"{label}: stopped with an error (code {code}).")
        for t in tail:
            print("        " + t, flush=True)
    return code


def keep(name, drive):
    """Copy a finished model and its log to the drive."""
    if QUICK:
        return
    dst = os.path.join(drive.root, "models", name)
    try:
        os.makedirs(dst, exist_ok=True)
        for f in ("best.pt", "last.pt"):
            if os.path.exists(os.path.join(RUN, "models", name, f)):
                shutil.copy2(os.path.join(RUN, "models", name, f), dst)
        shutil.copy2(os.path.join(RUN, name + ".log"), dst)
    except OSError:
        say("Could not copy the model to the drive. It is safe on C:, in " + os.path.join(RUN, "models", name))


def run(job, drive):
    name, label = job[:2]
    done = os.path.join(RUN, "models", name, "finished.txt")
    if os.path.exists(done):
        say(f"{label}: already finished.")
        return True
    errors = 0
    while errors < 4:
        if not drive.ok.wait(1):
            continue
        code = attempt(job, drive)
        if code == 0:
            with open(done, "w") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
            keep(name, drive)
            say(f"{label}: finished.")
            return True
        if code == "drive":
            say("Waiting for the drive, then loading again.")
            time.sleep(20)  # the watchdog needs a moment to notice as well
            continue
        errors += 1
        if errors < 4:
            say("Trying again from the last save in 20 seconds.")
            time.sleep(20)
    return False


def test_drive(drive):
    """Restart the drive's adapter once for real and see whether it comes back."""
    if not drive.helper:
        sys.exit("Without permission there is nothing to test.")
    print("Restarting the drive's USB adapter ...", flush=True)
    drive.remount(2)
    gone, t0 = False, time.time()
    while time.time() - t0 < 60:
        time.sleep(1)
        up = drive.answers(5)
        gone = gone or not up
        if up and "done" in open(os.path.join(RUN, "remount.log")).read():
            break
    print(open(os.path.join(RUN, "remount.log")).read())
    print("It worked: the drive went away and came back." if up and gone else
          "The drive answers, but it was never seen going away." if up else
          "The drive did not come back. Unplug it, wait 10 seconds and plug it in again.")


def main():
    os.makedirs(os.path.join(RUN, "models"), exist_ok=True)
    lock = open(os.path.join(RUN, "running.lock"), "w")
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        sys.exit("The training is already running in another window.")
    drive = Drive()
    if not drive.answers():
        print("The training library (D:/LEDJacket_Data/LEDJacket_music) is not there. Waiting for it ...", flush=True)
        while not drive.answers():
            time.sleep(3)
    if "--no-remount" not in sys.argv:
        drive.start_helper()
    if "--test-drive" in sys.argv:
        return test_drive(drive)
    import torch
    if not torch.cuda.is_available():
        sys.exit("The NVIDIA graphics card is not available. Restart the laptop and try again.")
    drive.ok.set()
    drive.start()
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)  # no automatic sleep while this runs; the lid still sleeps it
    ac, pct = power()
    print("Training on", torch.cuda.get_device_name(0) + (", plugged in." if ac else f", ON BATTERY ({pct}%): much slower. Plug in if you can."))
    print("Keep the lid open. To stop, close this window; start it again to carry on.\n", flush=True)
    ok = [run(j, drive) for j in JOBS]
    print("\n" + ("Both models are trained. Next time you are online, tell Claude to test them." if all(ok) else
                  "Not everything finished. Start this again to carry on, or show Claude the messages above."), flush=True)
    sys.exit(0 if all(ok) else 1)


if __name__ == "__main__":
    main()
