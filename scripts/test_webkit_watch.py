import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import webkit_watch as w  # noqa: E402

INDEX = '<a href="LATEST-UNSTABLE-2.55.2">u</a> <a href="LATEST-STABLE-2.54.5">s</a>'
SEC = ('<a href="/security/WSA-2026-0008.html">x</a><a href="/security/WSA-2026-0010.html">'
       '<a href="/security/WSA-2025-0012.html"><a href="/security/WSA-2026-0008.html">')
ADV = """<html><head><title>t</title><style>p{}</style></head><body>
<ul><li><p>Date Reported: <strong>December 18, 2026</strong></p></li></ul>
<ul><li><a name="CVE-2026-112697">CVE-2026-112697</a><ul>
<li>Versions affected: WebKitGTK and WPE WebKit before 2.54.3.</li></ul></li>
<li><a>CVE-2026-112702</a><ul><li>before 2.54.4.</li></ul></li>
<li>CVE-2026-112697 again</li></ul>%s</body></html>"""
NEWS = """What's new in the WebKitGTK 2.54.5 release?

  - Fix one.
  - Fix two.

What's new in the WebKitGTK 2.54.4 release?

  - Old.
"""
KEY_OK = "tru::1:1:1\npub:u:255:22:AAAA:1:2000000000::u:::scESC:::::::\nfpr:::::::::{f}:\nsub:u:255:22:BBBB:1:%s:::::s:::::\nfpr:::::::::BBBB:\n"


class T(unittest.TestCase):
    def test_latest(self):
        self.assertEqual(w.parse_latest_stable(INDEX), "2.54.5")
        self.assertIsNone(w.parse_latest_stable("nada"))

    def test_wsa(self):
        self.assertEqual(w.parse_wsa_ids(SEC),
                         ["WSA-2025-0012", "WSA-2026-0008", "WSA-2026-0010"])
        self.assertLess(w.wsa_sort_key("WSA-2025-0099"), w.wsa_sort_key("WSA-2026-0001"))
        self.assertLess(w.wsa_sort_key("WSA-2026-0009"), w.wsa_sort_key("WSA-2026-0010"))

    def test_versions(self):
        self.assertGreater(w.version_tuple("2.54.10"), w.version_tuple("2.54.9"))
        self.assertGreater(w.version_tuple("2.55.0"), w.version_tuple("2.54.99"))

    def test_advisory(self):
        a = w.parse_advisory(ADV % "")
        self.assertEqual(a["date"], "December 18, 2026")
        self.assertEqual(a["cves"], ["CVE-2026-112697", "CVE-2026-112702"])
        self.assertEqual(a["fixed_in"], "2.54.4")
        self.assertFalse(a["exploited"])
        b = w.parse_advisory(ADV % "<p>Apple is aware of a report that this may have been exploited.</p>")
        self.assertTrue(b["exploited"])

    def test_news(self):
        s = w.news_section(NEWS, "2.54.5")
        self.assertIn("Fix two", s)
        self.assertNotIn("Old", s)
        self.assertEqual(w.news_section(NEWS, "9.9.9"), "")

    def test_patched_files(self):
        p = "--- a/x\n+++ b/Source/a.cpp\n@@\n+++ b/Source/b.h\n+++ b/Source/a.cpp\n"
        self.assertEqual(w.patched_files([p]), ["Source/a.cpp", "Source/b.h"])
        self.assertEqual(w.patched_files([]), [])

    def test_urgency(self):
        self.assertIsNone(w.urgency([], None))
        self.assertEqual(w.urgency([{"exploited": False}], None), "normal")
        self.assertEqual(w.urgency([], "2.54.6"), "normal")
        self.assertEqual(w.urgency([{"exploited": True}], None), "critical")

    def test_report(self):
        adv = [{"id": "WSA-2026-0009", "date": "X", "cves": ["CVE-2026-1111"],
                "affected_before": ["2.54.6"], "fixed_in": "2.54.6", "exploited": True}]
        r = w.render_report("2026-12-22", "2.54.5", "2.54.6", "NEWS AQUI", adv,
                            ["Source/a.cpp"], ["aviso clave"], w.deadline_text(adv))
        for s in ("2.54.5 → 2.54.6", "NEWS AQUI", "CVE-2026-1111", "SÍ", "Source/a.cpp",
                  "aviso clave", "24-48 h"):
            self.assertIn(s, r)
        r2 = w.render_report("2026-12-22", None, "2.54.6", "", [], [], [],
                             w.deadline_text([]), has_patches=False)
        self.assertIn("No hay parches", r2)
        self.assertIn("cuando convenga", r2)

    def test_key_warnings(self):
        now = 1_990_000_000
        f = "AAAA"
        ok = KEY_OK.format(f=f) % "2100000000"
        self.assertEqual(w.key_warnings(ok, now, {f}), [])
        soon = KEY_OK.format(f=f) % str(now + 5 * 86400)
        ws = w.key_warnings(soon, now, {f})
        self.assertEqual(len(ws), 1)
        self.assertIn("5 días", ws[0])
        gone = KEY_OK.format(f=f) % str(now - 86400)
        self.assertIn("caducó", w.key_warnings(gone, now, {f})[0])
        mism = w.key_warnings(ok, now, {"CCCC"})
        self.assertTrue(any("NO coincide" in x for x in mism))
        self.assertTrue(any("falta" in x for x in mism))


if __name__ == "__main__":
    unittest.main()
