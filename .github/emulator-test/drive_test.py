#!/usr/bin/env python3
"""Drive MobileStudio Play36 test APK on an emulator via adb + uiautomator.

Stages (each screenshot + UI dump saved to OUT):
 1 install already done by workflow; grant permissions, launch
 2 onboarding: Next/Continue -> privacy Accept -> Grant buttons -> Finish installation
 3 wait home (Get started / Create project) up to SETUP_TIMEOUT
 4 terminal probe (best effort): open terminal, java -version
 5 create project: Create project -> Empty Activity -> name CiTestApp -> Create
 6 wait build: poll storage for *.apk under project dirs + UI success text,
    up to BUILD_TIMEOUT. Exit 0 only if built APK found or success text seen.
"""
import os, re, subprocess, sys, time, xml.etree.ElementTree as ET

PKG = "com.mobilestudio.app"
MAIN_ACTIVITY = "org.appdevforall.codeonthego.activities.SplashActivity"
OUT = os.environ.get("OUT_DIR", "emulator-out")
SETUP_TIMEOUT = int(os.environ.get("SETUP_TIMEOUT", "1800"))
BUILD_TIMEOUT = int(os.environ.get("BUILD_TIMEOUT", "3600"))
os.makedirs(OUT, exist_ok=True)
stage = [0]

def sh(*args, timeout=120):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    return r.stdout + r.stderr

def adb(*args, timeout=120):
    return sh("adb", *args, timeout=timeout)

def shot(name):
    stage[0] += 1
    p = f"{OUT}/{stage[0]:02d}-{name}.png"
    with open(p, "wb") as f:
        subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=f)
    dump(name)
    print(f"[shot] {p}", flush=True)

def dump(name="ui"):
    xml = adb("exec-out", "uiautomator", "dump", "/dev/tty", timeout=60)
    m = re.search(r"<\?xml.*</hierarchy>", xml, re.S)
    if m:
        open(f"{OUT}/{stage[0]:02d}-{name}.xml", "w").write(m.group(0))
        return m.group(0)
    return ""

def nodes(xml):
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    return list(root.iter("node"))

def find(xml, *texts):
    """Exact text match first, then substring (avoids tapping paragraphs)."""
    for exact in (True, False):
        for n in nodes(xml):
            label = (n.get("text", "") + " " + n.get("content-desc", "")).strip()
            for t in texts:
                hit = label.lower() == t.lower() if exact else t.lower() in label.lower()
                if hit:
                    m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds", ""))
                    if m:
                        x1, y1, x2, y2 = map(int, m.groups())
                        return (x1 + x2) // 2, (y1 + y2) // 2, label
    return None

def tap_text(*texts, wait=2):
    xml = dump()
    hit = find(xml, *texts)
    if hit:
        x, y, label = hit
        print(f"[tap] {label!r} at {x},{y}", flush=True)
        adb("shell", "input", "tap", str(x), str(y))
        time.sleep(wait)
        return True
    return False

def screen_texts(xml):
    return " | ".join(
        (n.get("text", "") or n.get("content-desc", ""))
        for n in nodes(xml) if n.get("text") or n.get("content-desc"))

def foreground_pkg():
    """Package of the currently focused/resumed window, or ''."""
    out = adb("shell", "dumpsys window windows | grep -E 'mCurrentFocus|mFocusedApp'",
              timeout=60)
    m = re.search(r"([a-zA-Z][\w.]+)/[\w.$]+", out)
    if m:
        return m.group(1)
    out = adb("shell", "dumpsys activity activities | grep -E 'topResumedActivity|mResumedActivity'",
              timeout=60)
    m = re.search(r"([a-zA-Z][\w.]+)/[\w.$]+", out)
    return m.group(1) if m else ""

def dismiss_anr(xml=None):
    """If an ANR / 'isn't responding' dialog is up, tap Wait (else Close app).

    Run 49121731028: Pixel Launcher ANR dialog sat over the home screen and
    the app never came to foreground. Returns True if a dialog was handled.
    """
    if xml is None:
        xml = dump()
    txt = screen_texts(xml)
    if "isn't responding" in txt or "is not responding" in txt or "Close app" in txt:
        print("[anr] dialog detected: " + txt[:300], flush=True)
        shot("anr-dialog")
        if tap_text("Wait", wait=3):
            return True
        if tap_text("Close app", wait=3):
            return True
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(2)
        return True
    return False

def suppress_error_dialogs():
    # Keep system ANR/crash dialogs from blocking UI automation.
    adb("shell", "settings put global hide_error_dialogs 1")
    adb("shell", "settings put secure anr_show_background 0")
    adb("shell", "settings put global anr_show_background 0")

def launch_app(attempts=6):
    """Launch explicitly and verify our package reaches foreground."""
    for i in range(1, attempts + 1):
        dismiss_anr()
        print(f"[launch] attempt {i}", flush=True)
        out = adb("shell", "am", "start", "-n", f"{PKG}/{MAIN_ACTIVITY}")
        print("[launch] " + out.strip()[:200], flush=True)
        for _ in range(6):  # up to ~60s per attempt
            time.sleep(10)
            if dismiss_anr():
                continue
            fg = foreground_pkg()
            print(f"[launch] foreground={fg!r}", flush=True)
            if fg == PKG:
                return True
        # Not foreground: clear whatever is in the way and retry.
        shot(f"launch-retry-{i}")
        adb("shell", "input", "keyevent", "KEYCODE_HOME")
        time.sleep(2)
        dismiss_anr()
        if i == attempts - 1:
            # last resort: monkey launcher intent
            adb("shell", "monkey", "-p", PKG, "-c",
                "android.intent.category.LAUNCHER", "1")
    return foreground_pkg() == PKG


def grant_permissions():
    perms = ["android.permission.POST_NOTIFICATIONS",
             "android.permission.READ_EXTERNAL_STORAGE",
             "android.permission.WRITE_EXTERNAL_STORAGE",
             "android.permission.CAMERA", "android.permission.RECORD_AUDIO"]
    for p in perms:
        adb("shell", "pm", "grant", PKG, p)
    for op in ["MANAGE_EXTERNAL_STORAGE", "SYSTEM_ALERT_WINDOW",
               "REQUEST_INSTALL_PACKAGES", "GET_USAGE_STATS"]:
        adb("shell", "appops", "set", "--uid", PKG, op, "allow")

def onboarding(deadline):
    """Tap through welcome/privacy/permissions until home or deadline."""
    last_shot = 0
    while time.time() < deadline:
        xml = dump()
        if dismiss_anr(xml):
            continue
        fg = foreground_pkg()
        # Settings/permission-controller are legitimate onboarding detours.
        if fg not in (PKG, "", "com.android.settings",
                      "com.google.android.permissioncontroller",
                      "com.android.permissioncontroller",
                      "com.android.packageinstaller"):
            print("[onboarding] app not foreground, relaunching", flush=True)
            launch_app(attempts=2)
            continue
        if time.time() - last_shot > 120:
            shot("setup-progress"); last_shot = time.time()
        txt = screen_texts(xml)
        if find(xml, "Get started", "Create project", "Create Project"):
            # 'Create project' also on settings page; home check below
            if "Finish installation" not in txt:
                return True
        if "Missing installation" in txt or "corrupt" in txt:
            shot("installation-error")
            print("[fail] installation error banner: " + txt[:500], flush=True)
            tap_text("Dismiss")
        # order matters: finish > accept > grant > next/continue > allow
        for label in ["Finish installation", "Keep offline", "Accept", "Grant", "Allow", "Continue", "Next", "NEXT", "OK", "Done", "Get started",
                      "Allow access to manage all files", "Allow",
                      "Next", "Continue", "Get started"]:
            if tap_text(label, wait=3):
                break
        else:
            time.sleep(5)
    return False

def find_built_apk():
    out = adb("shell",
              "find /sdcard -name '*.apk' -newer /sdcard/Download 2>/dev/null | head -20",
              timeout=60)
    paths = [l.strip() for l in out.splitlines()
             if l.strip().endswith(".apk") and "mobilestudio" not in l.lower()]
    return paths

def main():
    print(adb("shell", "getprop", "ro.build.version.sdk"), flush=True)
    grant_permissions()
    suppress_error_dialogs()
    # Upstream exits on x86 unless emulator flag file exists in Download
    adb("shell", "mkdir -p /sdcard/Download && touch /sdcard/Download/S153.txt")
    dismiss_anr()
    adb("logcat", "-c")
    if not launch_app():
        shot("launch-failed")
        print("[fail] app never reached foreground", flush=True)
        return 7
    shot("launch")

    if not onboarding(time.time() + SETUP_TIMEOUT):
        shot("setup-timeout")
        print("[fail] home screen not reached in setup timeout", flush=True)
        return 2
    shot("home")
    print("[ok] home reached", flush=True)

    # Create project (Empty Activity), name CiTestApp
    if not tap_text("Create project", "Create Project", wait=5):
        shot("no-create-button"); return 3
    shot("templates")
    for _ in range(6):
        if tap_text("Empty Activity", wait=5):
            break
        adb("shell", "input", "swipe", "500", "1600", "500", "600", "300")
        time.sleep(2)
    shot("project-settings")
    # project name field: tap first EditText, clear, type
    xml = dump()
    for n in nodes(xml):
        if "EditText" in n.get("class", ""):
            m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds", ""))
            if m:
                x1, y1, x2, y2 = map(int, m.groups())
                adb("shell", "input", "tap", str((x1+x2)//2), str((y1+y2)//2))
                time.sleep(1)
                adb("shell", "input", "keyevent", "KEYCODE_CTRL_A")
                adb("shell", "input", "text", "CiTestApp")
                adb("shell", "input", "keyevent", "KEYCODE_BACK")
                break
    shot("project-named")
    if not tap_text("Create project", "Create Project", "Create", wait=10):
        shot("no-create-confirm"); return 4
    shot("project-created")

    # Build may auto-start (initialization). Poll for APK / success / errors.
    deadline = time.time() + BUILD_TIMEOUT
    last_shot = 0
    while time.time() < deadline:
        apks = find_built_apk()
        if apks:
            print("[ok] built APK(s): " + ", ".join(apks), flush=True)
            shot("build-success")
            return 0
        xml = dump()
        if dismiss_anr(xml):
            continue
        txt = screen_texts(xml)
        if re.search(r"BUILD SUCCESSFUL|Build successful|successfully built", txt):
            print("[ok] success text: " + txt[:300], flush=True)
            shot("build-success-text")
            return 0
        if re.search(r"BUILD FAILED|Permission denied|exec.*failed", txt):
            print("[fail] build error text: " + txt[:500], flush=True)
            shot("build-failed")
            return 5
        # nudge: tap Run/Build if visible and idle-looking
        tap_text("Run", wait=1) if "CiTestApp" in txt else None
        if time.time() - last_shot > 300:
            shot("building"); last_shot = time.time()
        time.sleep(30)
    shot("build-timeout")
    print("[fail] no built APK within build timeout", flush=True)
    return 6

if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        with open(f"{OUT}/logcat.txt", "w") as f:
            f.write(adb("logcat", "-d", timeout=120))
        with open(f"{OUT}/storage-listing.txt", "w") as f:
            f.write(adb("shell", "ls -la /sdcard/ 2>/dev/null; "
                        "find /sdcard -maxdepth 3 -name '*.apk' 2>/dev/null",
                        timeout=60))
