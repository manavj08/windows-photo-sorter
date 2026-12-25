"""A pretend phone (no real ADB needed): checks parsing, duplicates, the opt-in delete and its safety checks."""
import hashlib, os, re, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import phone


class FakePhone:
    def __init__(self, files, installed=("com.keep.app",), obb=("com.gone.game", "com.keep.app")):
        self.files = dict(files)            # path -> bytes
        self.installed, self.obb = installed, obb
        self.cmds = []

    @staticmethod
    def unq(cmd):
        return re.search(r"'(.*)'", cmd).group(1).replace("'\\''", "'")

    def __call__(self, args, timeout):
        if args[0] == "devices":
            return 0, "List of devices attached\nABC123  device usb:1 product:x model:Pixel_7 device:y\nZZZ  unauthorized usb:2\n"
        cmd = args[3]
        self.cmds.append(cmd)
        if cmd.startswith("df"):
            return 0, "Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/fuse 1000000 400000 600000 40% /storage/emulated\n"
        if cmd.startswith("du -k -d 2"):
            return 0, "300000\t/sdcard/DCIM\n100000\t/sdcard/Download\n400000\t/sdcard\n"
        if cmd.startswith("pm list"):
            return 0, "".join(f"package:{p}\n" for p in self.installed)
        if cmd.startswith("ls /sdcard/Android/obb"):
            return 0, "\n".join(self.obb) + "\n"
        if cmd.startswith("ls /sdcard/Android/data"):
            return 0, "ls: /sdcard/Android/data: Permission denied\n"
        if cmd.startswith("du -sk"):
            return 0, "5000\t/x\n"
        if cmd.startswith("[ -d"):
            folder = re.search(r"-d '([^']+)'", cmd).group(1)
            return 0, "".join(f"{len(b)}|1700000000|{p}\n" for p, b in self.files.items() if p.startswith(folder + "/"))
        if cmd.startswith("sha256sum"):
            paths = [x.replace("'\\''", "'") for x in re.findall(r"'((?:[^']|'\\'')*)'", cmd)]
            return 0, "".join(f"{hashlib.sha256(self.files[p]).hexdigest()}  {p}\n" for p in paths if p in self.files)
        if cmd.startswith("rm --"):
            self.files.pop(self.unq(cmd), None)
            return 0, ""
        if cmd.startswith("[ -e"):
            return 0, "still\n" if self.unq(cmd) in self.files else ""
        return 1, ""


class PhoneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        phone.PLAN = os.path.join(self.tmp.name, "p.json")
        phone._plan = None
        phone.set_allow_delete(False)
        self.fp = FakePhone({"/sdcard/DCIM/Camera/a.jpg": b"x" * 500, "/sdcard/Download/a (1).jpg": b"x" * 500,
                             "/sdcard/WhatsApp/it's here.jpg": b"x" * 500, "/sdcard/DCIM/Camera/b.jpg": b"y" * 500,
                             "/sdcard/Download/c.mp4": b"z" * 900})
        phone.RUN = self.fp

    def tearDown(self):
        phone.RUN = None
        phone._plan = None
        self.tmp.cleanup()

    def test_devices_and_pick(self):
        self.assertEqual([d["state"] for d in phone.devices()], ["ready", "unauthorized"])
        self.assertEqual(phone.pick_device(), "ABC123")

    def test_scan_report_and_duplicates(self):
        s = phone.scan()
        self.assertEqual((s["files"], s["sets"], s["extra_files"]), (5, 1, 2))
        self.assertEqual(s["storage"]["free"], 600000 * 1024)
        self.assertEqual(s["storage"]["folders"][0]["path"], "/sdcard/DCIM")
        self.assertEqual([l["package"] for l in s["storage"]["leftovers"]], ["com.gone.game"])
        g = phone.dup_page()["groups"][0]
        self.assertEqual(os.path.basename(next(m for m in g["members"] if m["id"] == g["keeper"])["src"]), "a.jpg")   # DCIM beats Downloads

    def test_delete_is_off_by_default_and_guarded(self):
        phone.scan()
        g = phone.dup_page()["groups"][0]
        extra = next(m for m in g["members"] if m["id"] != g["keeper"])
        with self.assertRaises(phone.PhoneError):
            phone.delete_copy(g["gid"], extra["id"])
        self.assertIn(extra["src"], self.fp.files)                      # nothing was removed
        phone.set_allow_delete(True)
        with self.assertRaises(phone.PhoneError):
            phone.delete_copy(g["gid"], g["keeper"])                    # the kept copy is protected
        self.fp.files[extra["src"]] = b"changed!" * 10                  # changed since the scan
        with self.assertRaises(phone.PhoneError):
            phone.delete_copy(g["gid"], extra["id"])
        self.assertIn(extra["src"], self.fp.files)

    def test_delete_when_allowed(self):
        phone.scan()
        phone.set_allow_delete(True)
        g = phone.dup_page()["groups"][0]
        r = phone.delete_extras(g["gid"])
        self.assertEqual(r["deleted"], 2)
        self.assertEqual(len([p for p in self.fp.files if p.endswith(".jpg")]), 2)   # a.jpg kept, b.jpg untouched
        self.assertIn("/sdcard/DCIM/Camera/a.jpg", self.fp.files)
        self.assertEqual(phone.summary()["sets"], 0)

    def test_quote(self):
        self.assertEqual(phone.q("it's"), "'it'\\''s'")

    def test_no_adb_message(self):
        phone.RUN = None
        old = phone.adb_path
        phone.adb_path = lambda: None
        try:
            with self.assertRaises(phone.PhoneError):
                phone.devices()
        finally:
            phone.adb_path = old


if __name__ == "__main__":
    unittest.main()
