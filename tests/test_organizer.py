"""Run:  python -m unittest discover -s tests -v   (from the project folder)"""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import common
import organizer as o

ASSIGNMENT = "Assignment No. 05\nDepartment/Program: CSE\nSubject: Cloud Computing and Architecture Subject Teacher:\nName & sign\nAssignment No: 5 Date of Submission:\nMaximum Marks: 10"
UNIT = "UNIT-2\nCloud Enabling Technologies\nVirtualization hypervisor cloud cloud cloud SaaS IaaS PaaS multitenancy cloud security"
CERT = ("Confederation of Indian Industry (Cll)\nCertificate No. : 23CII-FJ26-81984\nThis is to certify that Mr. A\n"
        "has successfully cleared the assessment of _ Foundational Course on Applied Machine Learning and Al\nof Duration 1934 hrs")


def make_pdf(path, text):
    import pymupdf
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), text)
    d.save(path)


class Names(unittest.TestCase):
    def test_sanitize(self):
        self.assertEqual(o.sanitize('a<b>:"c/d\\e|f?g*'), "a b c d e f g")
        self.assertEqual(o.sanitize("CON"), "CON_")
        self.assertEqual(o.sanitize("name. "), "name")
        self.assertEqual(o.sanitize(""), "Untitled")
        self.assertLessEqual(len(o.sanitize("x" * 500)), 120)

    def test_folder_rejects_escape(self):
        for bad in ("..", "a/../b", "C:", "", "a/b/c/d/e/f/g"):
            with self.assertRaises(ValueError):
                o.clean_folder(bad)
        self.assertEqual(o.clean_folder("Documents\\College/Notes"), ["Documents", "College", "Notes"])


class Understanding(unittest.TestCase):
    def prop(self, text, fname="x.pdf"):
        return o.propose(fname, {"title": "", "text": text, "note": ""}, ".pdf")

    def test_assignment(self):
        p = self.prop(ASSIGNMENT, "Assignment_No__05_CCA.pdf")
        self.assertEqual(p["name"], "Assignment 5 Cloud Computing")
        self.assertEqual(p["folder"], "Documents/College/Cloud Computing/Assignments")

    def test_notes_subject_from_keywords(self):
        p = self.prop(UNIT, "Unit-2.pdf")
        self.assertEqual(p["name"], "Unit 2 Notes Cloud Computing")
        self.assertEqual(p["folder"], "Documents/College/Cloud Computing/Notes")

    def test_certificate_ocr_noise(self):
        p = self.prop(CERT, "Certificate.png")
        self.assertEqual(p["name"], "Certificate of CII - Foundational Course on Applied Machine Learning and AI")
        self.assertEqual(p["folder"], "Documents/Certificates")

    def test_unknown_goes_to_review(self):
        p = self.prop("hello world", "scan0042.pdf")
        self.assertEqual((p["confidence"], p["folder"]), ("low", "_Review"))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.src, self.dst = os.path.join(t, "in"), os.path.join(t, "out")
        os.makedirs(self.src)
        o.PLAN, o.RUNS = os.path.join(t, "plan.json"), os.path.join(t, "runs")
        o.reset_store()

    def tearDown(self):
        self.tmp.cleanup()
        o.reset_store()

    def noise_image(self, path, exif=None):
        from PIL import Image
        import random
        r = random.Random(1)
        im = Image.new("RGB", (400, 400))
        im.putdata([(r.randrange(256), r.randrange(256), r.randrange(256)) for _ in range(160000)])
        im.save(path, quality=95, **({"exif": exif} if exif else {}))


class Flow(Base):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.src, "sub"))
        make_pdf(os.path.join(self.src, "a.pdf"), "Assignment No. 3\nSubject: Cloud Computing\nDate of Submission")
        make_pdf(os.path.join(self.src, "sub", "b.pdf"), "Assignment No. 3\nSubject: Cloud Computing\nDate of Submission")
        make_pdf(os.path.join(self.src, "mystery.pdf"), "zzz")

    def test_scan_changes_nothing(self):
        before = sorted(os.listdir(self.src))
        plan = o.scan(self.src, self.dst)
        self.assertEqual(sorted(os.listdir(self.src)), before)
        self.assertFalse(os.path.exists(self.dst))
        names = [i["new_name"] for i in o.items_page(0, 50, {"type": "Assignment"})["items"]]
        self.assertEqual(sorted(names), ["Assignment 3 Cloud Computing (2).pdf", "Assignment 3 Cloud Computing.pdf"])
        self.assertEqual(plan["items"], 3)

    def test_only_approved_files_move_then_undo(self):
        o.scan(self.src, self.dst)
        o.set_approved(False, flt={"confidence": "low"})
        r = o.apply_plan()
        self.assertEqual(r["moved"], 2)
        self.assertTrue(os.path.exists(os.path.join(self.src, "mystery.pdf")))        # not approved: untouched
        self.assertFalse(os.path.exists(os.path.join(self.src, "a.pdf")))
        self.assertTrue(os.path.exists(os.path.join(self.dst, "Documents", "College", "Cloud Computing", "Assignments", "Assignment 3 Cloud Computing.pdf")))
        self.assertTrue(os.path.exists(os.path.join(self.dst, "move_log.csv")))
        u = o.undo_last()
        self.assertEqual(u["restored"], 2)
        self.assertTrue(os.path.exists(os.path.join(self.src, "a.pdf")))
        self.assertTrue(os.path.exists(os.path.join(self.src, "sub", "b.pdf")))
        self.assertFalse(os.path.exists(os.path.join(self.dst, "Documents")))        # empty folders cleaned
        with self.assertRaises(ValueError):
            o.undo_last()

    def test_edit_and_escape(self):
        o.scan(self.src, self.dst)
        with self.assertRaises(ValueError):
            o.edit_item(0, folder="../../evil")
        with self.assertRaises(ValueError):
            o.get_item(999)
        it = o.edit_item(0, name="My file", folder="Documents/Mine")
        self.assertTrue(it["new_name"].endswith(".pdf"))
        self.assertEqual(it["folder"], "Documents/Mine")

    def test_stop_during_move_keeps_undo(self):
        o.scan(self.src, self.dst)
        ctl = o.Control()
        o.set_approved(True)
        def pr(phase, n, total, cur):
            if phase == "moving" and n == 1:
                ctl.halt()
        r = o.apply_plan(pr, ctl)
        self.assertTrue(r["stopped"])
        self.assertEqual(r["moved"], 1)
        self.assertEqual(o.undo_last()["restored"], 1)

    def test_system_dir_and_same_dest_refused(self):
        sysdir = os.path.join(self.tmp.name, "Windows", "x")
        os.makedirs(sysdir)
        with self.assertRaises(ValueError):
            o.check_source(sysdir)
        with self.assertRaises(ValueError):
            o.scan(self.src, self.src)

    def test_default_dest_for_drive_root(self):
        root = os.path.abspath(os.sep)
        self.assertEqual(o.default_dest([root]), os.path.join(root, "Organized"))


class WholeDrive(Base):
    def test_walk_skips_apps_projects_system_hidden(self):
        t = self.src
        for d, files in {"proj": ["package.json", "doc1.pdf"], "app": ["lib.dll", "doc2.pdf"], "Windows": ["doc3.pdf"],
                         "node_modules": ["doc4.pdf"], ".hidden": ["doc5.pdf"], "ok": ["good.pdf"], "ok/deeper": ["good2.pdf"]}.items():
            os.makedirs(os.path.join(t, d), exist_ok=True)
            for f in files:
                if f.endswith(".pdf"):
                    make_pdf(os.path.join(t, d, f), "Invoice amount due tax receipt")
                else:
                    open(os.path.join(t, d, f), "w").close()
        plan = o.scan(t, self.dst)
        got = sorted(i["old_name"] for i in o.items_page(0, 50)["items"])
        self.assertEqual(got, ["good.pdf", "good2.pdf"])
        self.assertEqual((plan["stats"]["project_folders"], plan["stats"]["app_folders"]), (1, 1))

    def test_nested_sources_are_merged(self):
        inner = os.path.join(self.src, "inner")
        os.makedirs(inner)
        self.assertEqual(o.clean_sources([inner, self.src, self.src]), [os.path.abspath(self.src)])

    def test_cloud_only_flag(self):
        self.assertTrue(o.is_cloud_only(0x400000))
        self.assertTrue(o.is_cloud_only(0x1000 | 0x20))
        self.assertFalse(o.is_cloud_only(0x20))

    def test_photos_screenshots_videos_and_filters(self):
        from PIL import Image
        ex = Image.Exif()
        ex[271], ex[306] = "TestCam", "2021:05:04 10:11:12"
        self.noise_image(os.path.join(self.src, "IMG_0001.jpg"), ex.tobytes())
        self.noise_image(os.path.join(self.src, "Screenshot 1.png"))
        tiny = os.path.join(self.src, "icon.png")
        Image.new("RGB", (16, 16)).save(tiny)
        open(os.path.join(self.src, "clip.mp4"), "wb").write(b"x" * 100)
        open(os.path.join(self.src, "Screen Recording 1.mp4"), "wb").write(b"x" * 100)
        plan = o.scan(self.src, self.dst)
        where = {i["old_name"]: i["folder"] for i in o.items_page(0, 50)["items"]}
        self.assertEqual(where["IMG_0001.jpg"], "Images/Photos/2021")
        self.assertEqual(where["Screenshot 1.png"], "Images/Screenshots")
        self.assertEqual(where["Screen Recording 1.mp4"], "Videos/Screen Recordings")
        self.assertTrue(where["clip.mp4"].startswith("Videos/20"))
        self.assertNotIn("icon.png", where)                 # under the minimum size
        self.assertEqual(plan["stats"]["small"], 1)
        o.scan(self.src, self.dst, {"photos": False, "videos": False})
        left = [i["old_name"] for i in o.items_page(0, 50)["items"]]
        self.assertEqual(left, [])

    def test_zip_and_programs_sorted_apart_and_renamed_copies_found(self):
        import shutil
        open(os.path.join(self.src, "backup.zip"), "wb").write(b"PK" + b"z" * 2000)
        shutil.copy(os.path.join(self.src, "backup.zip"), os.path.join(self.src, "totally different name.zip"))
        open(os.path.join(self.src, "Setup.exe"), "wb").write(b"MZ" + b"e" * 2000)
        o.scan(self.src, self.dst)
        where = {i["old_name"]: (i["folder"], i["new_name"]) for i in o.items_page(0, 50)["items"]}
        with open(os.path.join(self.src, "page.html"), "w") as f: f.write("<html></html>")
        with open(os.path.join(self.src, "tool.py"), "w") as f: f.write("print(1)")
        o.scan(self.src, self.dst)
        where = {i["old_name"]: (i["folder"], i["new_name"]) for i in o.items_page(0, 50)["items"]}
        self.assertEqual(where["backup.zip"], ("Other file types/ZIP", "backup.zip"))
        self.assertEqual(where["totally different name.zip"][0], "Other file types/ZIP")
        self.assertEqual(where["Setup.exe"][0], "Other file types/EXE")
        self.assertNotIn("page.html", where)                      # code and web files are left alone
        self.assertNotIn("tool.py", where)
        self.assertEqual(o.find_duplicates()["sets"], 1)        # same content, different name

    def test_large_files_report(self):
        open(os.path.join(self.src, "big.bin"), "wb").write(b"x" * 5000)
        open(os.path.join(self.src, "small.bin"), "wb").write(b"x" * 10)
        o.scan(self.src, self.dst)
        self.assertEqual(os.path.basename(o.large_files()[0]["path"]), "big.bin")

    def test_pool_and_partial_scan(self):
        for n in range(120):
            make_pdf(os.path.join(self.src, f"f{n}.pdf"), f"Assignment No. {n}\nSubject: Cloud Computing\nDate of Submission")
        s = o.scan(self.src, self.dst)                                  # 120 files: uses worker processes
        self.assertEqual(s["items"], 120)
        self.assertFalse(s["partial"])
        ctl = o.Control()
        s = o.scan(self.src, self.dst, None, lambda ph, n, t, c: ctl.halt() if ph == "reading" else None, ctl)
        self.assertTrue(s["partial"])
        self.assertEqual(s["items"], 48)

    def test_stop_while_finding(self):
        ctl = o.Control()
        ctl.halt()
        with self.assertRaises(o.Cancelled):
            o.scan(self.src, self.dst, None, None, ctl)


class Duplicates(Base):
    def setUp(self):
        super().setUp()
        for d in ("Downloads", "Docs"):
            os.makedirs(os.path.join(self.src, d))
        make_pdf(os.path.join(self.src, "Docs", "report.pdf"), "Invoice amount due tax receipt")
        import shutil
        shutil.copy(os.path.join(self.src, "Docs", "report.pdf"), os.path.join(self.src, "Downloads", "report (1).pdf"))
        shutil.copy(os.path.join(self.src, "Docs", "report.pdf"), os.path.join(self.src, "Downloads", "other name.pdf"))
        make_pdf(os.path.join(self.src, "Docs", "different.pdf"), "Invoice amount due tax receipt 2")
        o.scan(self.src, self.dst)

    def test_finds_sets_and_keeps_best_copy(self):
        s = o.find_duplicates()
        self.assertEqual((s["sets"], s["extra_files"]), (1, 2))
        g = o.dup_page()["groups"][0]
        self.assertEqual(os.path.basename(next(m for m in g["members"] if m["id"] == g["keeper"])["src"]), "report.pdf")
        ticked = [i["old_name"] for i in o.items_page(0, 50, {"approved": True})["items"]]
        self.assertEqual(sorted(ticked), ["different.pdf", "report.pdf"])      # extra copies stay out of the sorted folders

    def test_keep_this_one_instead_swaps_ticks(self):
        o.find_duplicates()
        g = o.dup_page()["groups"][0]
        other = next(m for m in g["members"] if m["id"] != g["keeper"])
        o.set_keeper(g["gid"], other["id"])
        ticked = [i["old_name"] for i in o.items_page(0, 50, {"approved": True})["items"]]
        self.assertIn(other["name"], ticked)
        self.assertNotIn("report.pdf", ticked)
        with self.assertRaises(ValueError):
            o.delete_copy(g["gid"], other["id"])                                # the kept copy is protected

    def test_delete_goes_to_trash_function_and_shrinks_set(self):
        o.find_duplicates()
        trashed = []
        o._trash = trashed.append
        g = o.dup_page()["groups"][0]
        extras = [m for m in g["members"] if m["id"] != g["keeper"]]
        o.delete_copy(g["gid"], extras[0]["id"])
        self.assertEqual(trashed, [extras[0]["src"]])
        self.assertEqual(o.dup_page()["groups"][0]["members"].__len__(), 2)
        o.delete_copy(g["gid"], extras[1]["id"])
        self.assertEqual(o.dup_summary()["sets"], 0)                          # a lone file is no longer a duplicate

    def test_delete_refused_when_keeper_missing_or_onedrive_unconfirmed(self):
        o.find_duplicates()
        o._trash = lambda p: None
        g = o.dup_page()["groups"][0]
        keep = next(m for m in g["members"] if m["id"] == g["keeper"])
        extra = next(m for m in g["members"] if m["id"] != g["keeper"])
        os.rename(keep["src"], keep["src"] + ".gone")
        with self.assertRaises(ValueError):
            o.delete_copy(g["gid"], extra["id"])
        os.rename(keep["src"] + ".gone", keep["src"])
        self.assertTrue(o.in_onedrive(r"C:\Users\a\OneDrive\x.pdf"))
        extra["src"] = extra["src"]
        o._group(g["gid"])["members"][[m["id"] for m in o._group(g["gid"])["members"]].index(extra["id"])]["src"] = os.path.join(self.src, "OneDrive", "x.pdf")
        with self.assertRaises(ValueError):
            o.delete_copy(g["gid"], extra["id"])

    def test_near_copies_by_text(self):
        base = " ".join(f"Cloud computing unit {n} covers virtualization hypervisor and elasticity in detail." for n in range(40))
        edited = base.replace("unit 3 ", "chapter 3 ") + " One extra closing sentence added here."
        other = " ".join(f"Totally different words about databases normalization transaction number {n} here." for n in range(40))
        import docx
        for name, text in (("a.docx", base), ("b.docx", edited), ("c.docx", other)):
            d = docx.Document()
            d.add_paragraph(text)
            d.save(os.path.join(self.src, "Docs", name))
        o.scan(self.src, self.dst)
        s = o.find_duplicates()
        near = [g for g in o.dup_page()["groups"] if g["kind"] == "near"]
        self.assertEqual(len(near), 1)
        self.assertEqual(sorted(m["name"] for m in near[0]["members"]), ["a.docx", "b.docx"])
        self.assertGreaterEqual(near[0]["similarity"], 0.85)

    def test_apply_moves_only_the_keeper(self):
        o.find_duplicates()
        r = o.apply_plan()
        self.assertEqual(r["moved"], 2)
        self.assertTrue(os.path.exists(os.path.join(self.src, "Downloads", "other name.pdf")))
        g = o.dup_page()["groups"][0]
        self.assertTrue(all(m["exists"] for m in g["members"]))                 # sets follow the files to their new place


class Utf8(unittest.TestCase):
    def test_roundtrip_non_ascii(self):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "c.json")
            common.save(p, [{"label": "Résumé ✈ 写真"}])
            self.assertEqual(common.load(p)[0]["label"], "Résumé ✈ 写真")


if __name__ == "__main__":
    unittest.main()
