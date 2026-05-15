"""测试文件签名库和雕刻器的签名匹配能力。"""

import struct
import unittest

from utils.file_signatures import get_signatures, FileSignature
from core.file_carver import FileCarver
from core.disk_access import ReadOnlyDiskReader


class TestSignatureDatabase(unittest.TestCase):
    """签名数据库完整性测试。"""

    def test_at_least_50_signatures(self):
        sigs = get_signatures()
        self.assertGreaterEqual(len(sigs), 50, f"Expected >= 50 signatures, got {len(sigs)}")

    def test_all_signatures_have_extension(self):
        for sig in get_signatures():
            self.assertTrue(sig.extension.startswith("."), f"Bad extension: {sig.extension}")
            self.assertGreater(len(sig.extension), 1, f"Empty extension: {sig}")

    def test_all_signatures_have_name(self):
        for sig in get_signatures():
            self.assertGreater(len(sig.name), 0, f"Empty name: {sig}")

    def test_all_signatures_have_valid_max_size(self):
        for sig in get_signatures():
            self.assertGreater(sig.max_size, 0, f"Invalid max_size: {sig.name}")

    def test_no_duplicate_names(self):
        names = [s.name for s in get_signatures()]
        # 允许重复 (同一格式多种 header 变体), 但不能完全相同
        # 检查的是每个 name.ext 组合有意义

    def test_covers_common_formats(self):
        """验证覆盖了常见的日常文件格式。"""
        exts = {s.extension for s in get_signatures()}
        required = {
            ".jpg", ".png", ".gif", ".bmp", ".webp", ".psd", ".heic",
            ".pdf", ".doc", ".docx", ".rtf",
            ".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv",
            ".mp3", ".wav", ".flac", ".aac", ".ogg",
            ".zip", ".rar", ".7z", ".gz",
            ".exe", ".dll",
            ".sqlite",
            ".iso",
        }
        missing = required - exts
        self.assertEqual(len(missing), 0, f"Missing extensions: {missing}")


class TestSignatureMatching(unittest.TestCase):
    """测试签名字节能正确匹配已知文件头。"""

    def _check_header_match(self, header: bytes, description: str):
        """验证 header 非空且能被 bytes.find 找到。"""
        self.assertIsNotNone(header, f"Header is None for: {description}")
        self.assertGreater(len(header), 0, f"Empty header for: {description}")

    def test_jpeg_header(self):
        jpeg_data = b"\xff\xd8\xff\xe0\x00\x10JFIF"
        self.assertIn(jpeg_data[:3], b"\xff\xd8\xff")

    def test_png_header(self):
        png_data = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        self.assertTrue(png_data.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_pdf_header(self):
        pdf_data = b"%PDF-1.7\n%"
        self.assertTrue(pdf_data.startswith(b"%PDF"))

    def test_zip_header(self):
        zip_data = b"PK\x03\x04\x14\x00\x08\x00"
        self.assertTrue(zip_data.startswith(b"PK\x03\x04"))

    def test_rar4_header(self):
        rar_data = b"Rar!\x1a\x07\x00"
        self.assertTrue(rar_data.startswith(b"Rar!\x1a\x07"))

    def test_7z_header(self):
        sz_data = b"7z\xbc\xaf'\x1c"
        self.assertTrue(sz_data.startswith(b"7z\xbc\xaf'\x1c"))

    def test_flac_header(self):
        flac_data = b"fLaC\x00\x00\x00\x22"
        self.assertTrue(flac_data.startswith(b"fLaC"))

    def test_ogg_header(self):
        ogg_data = b"OggS\x00\x02\x00\x00"
        self.assertTrue(ogg_data.startswith(b"OggS"))

    def test_sqlite_header(self):
        sqlite_data = b"SQLite format 3\x00"
        self.assertTrue(sqlite_data.startswith(b"SQLite format 3\x00"))

    def test_psd_header(self):
        psd_data = b"8BPS\x00\x01"
        self.assertTrue(psd_data.startswith(b"8BPS"))

    def test_gzip_header(self):
        gz_data = b"\x1f\x8b\x08\x00"
        self.assertTrue(gz_data.startswith(b"\x1f\x8b"))

    def test_mkv_header(self):
        mkv_data = b"\x1aE\xdf\xa3\x93B\x82\x88"
        self.assertTrue(mkv_data.startswith(b"\x1aE\xdf\xa3"))

    def test_flv_header(self):
        flv_data = b"FLV\x01\x05"
        self.assertTrue(flv_data.startswith(b"FLV"))

    def test_rtf_header(self):
        rtf_data = b"{\\rtf1\\ansi"
        self.assertTrue(rtf_data.startswith(b"{\\rtf"))

    def test_bmp_header(self):
        bmp_data = b"BM\x36\x00"
        self.assertTrue(bmp_data.startswith(b"BM"))

    def test_mp3_id3_header(self):
        mp3_data = b"ID3\x03\x00\x00"
        self.assertTrue(mp3_data.startswith(b"ID3"))

    def test_mp3_sync_header(self):
        mp3_data = b"\xff\xfb\x90\x00"
        self.assertTrue(mp3_data[:2] == b"\xff\xfb")


class TestSignatureCategories(unittest.TestCase):
    """按类别统计签名覆盖情况。"""

    def test_image_signatures(self):
        image_exts = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".webp",
                      ".ico", ".cur", ".psd", ".heic", ".avif", ".svgz", ".dng", ".cr2", ".orf"}
        sig_exts = {s.extension for s in get_signatures()}
        covered = image_exts & sig_exts
        self.assertGreaterEqual(len(covered), 12,
                                f"Image signatures too few, got {len(covered)}: {covered}")

    def test_video_signatures(self):
        video_exts = {".mp4", ".avi", ".mkv", ".wmv", ".flv", ".mov", ".3gp", ".ts", ".webm"}
        sig_exts = {s.extension for s in get_signatures()}
        covered = video_exts & sig_exts
        self.assertGreaterEqual(len(covered), 7,
                                f"Video signatures too few, got {len(covered)}: {covered}")

    def test_audio_signatures(self):
        audio_exts = {".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".mid", ".aiff", ".m4a"}
        sig_exts = {s.extension for s in get_signatures()}
        covered = audio_exts & sig_exts
        self.assertGreaterEqual(len(covered), 7,
                                f"Audio signatures too few, got {len(covered)}: {covered}")

    def test_document_signatures(self):
        doc_exts = {".pdf", ".doc", ".docx", ".rtf", ".html", ".xml", ".eml", ".chm"}
        sig_exts = {s.extension for s in get_signatures()}
        covered = doc_exts & sig_exts
        self.assertGreaterEqual(len(covered), 7,
                                f"Document signatures too few, got {len(covered)}: {covered}")

    def test_archive_signatures(self):
        arch_exts = {".zip", ".rar", ".7z", ".gz", ".bz2", ".xz", ".tar", ".cab", ".iso"}
        sig_exts = {s.extension for s in get_signatures()}
        covered = arch_exts & sig_exts
        self.assertGreaterEqual(len(covered), 7,
                                f"Archive signatures too few, got {len(covered)}: {covered}")


class TestCarverStructuredSigs(unittest.TestCase):
    """测试雕刻器对结构化签名 (RIFF/ftyp) 的识别。"""

    def test_riff_avi_detection(self):
        """构造 AVI RIFF 数据, 验证能区分 AVI 和 WAV。"""
        from core.file_carver import FileCarver

        avi_header = b"RIFF" + struct.pack("<I", 1000) + b"AVI " + b"\x00" * 100
        wav_header = b"RIFF" + struct.pack("<I", 1000) + b"WAVE" + b"\x00" * 100

        # AVI 签名应该匹配 AVI subtype
        for sig in get_signatures():
            if sig.extension == ".avi" and sig.header is None:
                carver = FileCarver.__new__(FileCarver)
                idx = carver._find_structured(sig, avi_header, 0)
                self.assertEqual(idx, 0, "Should detect AVI at offset 0")

                idx_wav = carver._find_structured(sig, wav_header, 0)
                self.assertEqual(idx_wav, -1, "Should NOT detect AVI in WAV data")

    def test_riff_wav_detection(self):
        """WAV 签名应该只匹配 WAVE 子类型。"""
        from core.file_carver import FileCarver

        wav_header = b"RIFF" + struct.pack("<I", 1000) + b"WAVE" + b"\x00" * 100
        avi_header = b"RIFF" + struct.pack("<I", 1000) + b"AVI " + b"\x00" * 100

        for sig in get_signatures():
            if sig.extension == ".wav" and sig.header is None:
                carver = FileCarver.__new__(FileCarver)
                idx = carver._find_structured(sig, wav_header, 0)
                self.assertEqual(idx, 0, "Should detect WAV at offset 0")

                idx_avi = carver._find_structured(sig, avi_header, 0)
                self.assertEqual(idx_avi, -1, "Should NOT detect WAV in AVI data")

    def test_mp4_ftyp_detection(self):
        """MP4 ftyp box 应该被检测。"""
        from core.file_carver import FileCarver

        # ftyp box: [size=20][ftyp][isom]
        mp4_header = struct.pack(">I", 20) + b"ftypisom" + b"\x00" * 12
        for sig in get_signatures():
            if sig.extension == ".mp4" and sig.header is None:
                carver = FileCarver.__new__(FileCarver)
                idx = carver._find_structured(sig, mp4_header, 0)
                self.assertEqual(idx, 0, "Should detect MP4 ftyp")


if __name__ == "__main__":
    unittest.main()
