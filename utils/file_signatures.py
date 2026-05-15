"""文件签名数据库 - 用于原始文件雕刻。

按类别组织: 图片、文档、视频、音频、压缩包、数据库、邮件、虚拟磁盘等。
每种签名包含: 文件类型名、扩展名、文件头 (header)、文件尾 (footer, 可选)、最大合理大小。
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class FileSignature:
    name: str
    extension: str
    header: bytes
    footer: bytes | None
    max_size: int


def _hex(hex_str: str) -> bytes:
    return bytes.fromhex(hex_str.replace(" ", ""))


# fmt: off
SIGNATURES: list[FileSignature] = [
    # ==================== 图片 ====================
    FileSignature("JPEG",              ".jpg",   b"\xff\xd8\xff",                          b"\xff\xd9",                      100 * 1024 * 1024),
    FileSignature("PNG",               ".png",   b"\x89PNG\r\n\x1a\n",                    b"IEND\xaeB`\x82",                100 * 1024 * 1024),
    FileSignature("GIF87a",            ".gif",   b"GIF87a",                                b"\x00;",                         50 * 1024 * 1024),
    FileSignature("GIF89a",            ".gif",   b"GIF89a",                                b"\x00;",                         50 * 1024 * 1024),
    FileSignature("BMP",               ".bmp",   b"BM",                                    None,                             100 * 1024 * 1024),
    FileSignature("TIFF-LE",           ".tiff",  b"II\x2a\x00",                           None,                             200 * 1024 * 1024),
    FileSignature("TIFF-BE",           ".tiff",  b"MM\x00\x2a",                           None,                             200 * 1024 * 1024),
    FileSignature("WebP",              ".webp",  b"RIFF",                                  None,                             200 * 1024 * 1024),
    FileSignature("ICO",               ".ico",   b"\x00\x00\x01\x00",                     None,                             10 * 1024 * 1024),
    FileSignature("CUR",               ".cur",   b"\x00\x00\x02\x00",                     None,                             10 * 1024 * 1024),
    FileSignature("PSD",               ".psd",   b"8BPS",                                  None,                             2 * 1024 * 1024 * 1024),
    FileSignature("HEIF",              ".heic",  _hex("00 00 00 18 66 74 79 70 68 65 69 63"), None,                         500 * 1024 * 1024),
    FileSignature("AVIF",              ".avif",  _hex("00 00 00 18 66 74 79 70 61 76 69 66"), None,                         500 * 1024 * 1024),
    FileSignature("SVG (compressed)",  ".svgz",  b"\x1f\x8b",                              None,                             10 * 1024 * 1024),
    FileSignature("DNG",               ".dng",   b"\x49\x49\x2a\x00",                     None,                             4 * 1024 * 1024 * 1024),
    FileSignature("CR2",               ".cr2",   b"\x49\x49\x2a\x10",                     None,                             4 * 1024 * 1024 * 1024),
    FileSignature("ORF",               ".orf",   b"IIRO",                                  None,                             4 * 1024 * 1024 * 1024),

    # ==================== 文档 ====================
    FileSignature("PDF",               ".pdf",   b"%PDF",                                  b"%%EOF",                         2 * 1024 * 1024 * 1024),
    FileSignature("DOC",               ".doc",   _hex("d0 cf 11 e0 a1 b1 1a e1"),         None,                             500 * 1024 * 1024),
    FileSignature("DOCX/DOCX/DOCX",    ".docx",  b"PK\x03\x04",                           None,                             500 * 1024 * 1024),
    FileSignature("RTF",               ".rtf",   b"{\\rtf",                                None,                             100 * 1024 * 1024),
    FileSignature("TXT/UTF-8-BOM",     ".txt",   b"\xef\xbb\xbf",                         None,                             50 * 1024 * 1024),
    FileSignature("TXT/UTF-16-LE-BOM", ".txt",   b"\xff\xfe",                             None,                             50 * 1024 * 1024),
    FileSignature("TXT/UTF-16-BE-BOM", ".txt",   b"\xfe\xff",                             None,                             50 * 1024 * 1024),
    FileSignature("CHM",               ".chm",   b"ITSF",                                  None,                             200 * 1024 * 1024),
    FileSignature("EML",               ".eml",   b"Return-Path:",                          None,                             100 * 1024 * 1024),
    FileSignature("EML-2",             ".eml",   b"From: ",                                None,                             100 * 1024 * 1024),
    FileSignature("MHT",               ".mht",   b"From: <",                               None,                             100 * 1024 * 1024),
    FileSignature("HTML",              ".html",  b"<!DOCTYPE",                             None,                             50 * 1024 * 1024),
    FileSignature("HTML-2",            ".html",  b"<html",                                 None,                             50 * 1024 * 1024),
    FileSignature("XML",               ".xml",   b"<?xml",                                 None,                             100 * 1024 * 1024),

    # ==================== 视频 ====================
    FileSignature("MP4",               ".mp4",   None,                                     None,                             4 * 1024 * 1024 * 1024),
    FileSignature("AVI",               ".avi",   b"RIFF",                                  None,                             4 * 1024 * 1024 * 1024),
    FileSignature("MKV",               ".mkv",   b"\x1aE\xdf\xa3",                        None,                             4 * 1024 * 1024 * 1024),
    FileSignature("WMV/ASF",           ".wmv",   b"\x30\x26\xb2\x75\x8e\x66\xcf\x11",    None,                             4 * 1024 * 1024 * 1024),
    FileSignature("FLV",               ".flv",   b"FLV",                                   None,                             4 * 1024 * 1024 * 1024),
    FileSignature("MOV",               ".mov",   None,                                     None,                             4 * 1024 * 1024 * 1024),
    FileSignature("3GP",               ".3gp",   None,                                     None,                             2 * 1024 * 1024 * 1024),
    FileSignature("MPEG-TS",           ".ts",    b"\x47",                                  None,                             4 * 1024 * 1024 * 1024),
    FileSignature("WebM",              ".webm",  b"\x1aE\xdf\xa3",                        None,                             4 * 1024 * 1024 * 1024),

    # ==================== 音频 ====================
    FileSignature("MP3-ID3",           ".mp3",   b"ID3",                                   None,                             100 * 1024 * 1024),
    FileSignature("MP3",               ".mp3",   b"\xff\xfb",                              None,                             100 * 1024 * 1024),
    FileSignature("MP3-2",             ".mp3",   b"\xff\xf3",                              None,                             100 * 1024 * 1024),
    FileSignature("MP3-3",             ".mp3",   b"\xff\xf2",                              None,                             100 * 1024 * 1024),
    FileSignature("WAV",               ".wav",   b"RIFF",                                  None,                             2 * 1024 * 1024 * 1024),
    FileSignature("FLAC",              ".flac",  b"fLaC",                                  None,                             500 * 1024 * 1024),
    FileSignature("AAC-ADTS",          ".aac",   b"\xff\xf1",                              None,                             200 * 1024 * 1024),
    FileSignature("AAC-ADTS-2",        ".aac",   b"\xff\xf9",                              None,                             200 * 1024 * 1024),
    FileSignature("OGG",               ".ogg",   b"OggS",                                  None,                             500 * 1024 * 1024),
    FileSignature("WMA",               ".wma",   b"\x30\x26\xb2\x75\x8e\x66\xcf\x11",    None,                             200 * 1024 * 1024),
    FileSignature("MIDI",              ".mid",   b"MThd",                                  None,                             10 * 1024 * 1024),
    FileSignature("AIFF",              ".aiff",  b"FORM",                                  None,                             2 * 1024 * 1024 * 1024),
    FileSignature("M4A",               ".m4a",   None,                                     None,                             500 * 1024 * 1024),

    # ==================== 压缩包 ====================
    FileSignature("ZIP/DOCX/XLSX/PPTX", ".zip",  b"PK\x03\x04",                           None,                             2 * 1024 * 1024 * 1024),
    FileSignature("RAR4",              ".rar",   b"Rar!\x1a\x07",                         None,                             2 * 1024 * 1024 * 1024),
    FileSignature("RAR5",              ".rar",   b"Rar!\x1a\x07\x01\x00",                None,                             2 * 1024 * 1024 * 1024),
    FileSignature("7-Zip",             ".7z",    b"7z\xbc\xaf'\x1c",                     None,                             2 * 1024 * 1024 * 1024),
    FileSignature("GZIP",              ".gz",    b"\x1f\x8b",                              None,                             2 * 1024 * 1024 * 1024),
    FileSignature("BZ2",               ".bz2",   b"BZ",                                    None,                             2 * 1024 * 1024 * 1024),
    FileSignature("XZ",                ".xz",    b"\xfd7zXZ\x00",                        None,                             2 * 1024 * 1024 * 1024),
    FileSignature("TAR",               ".tar",   None,                                     None,                             2 * 1024 * 1024 * 1024),
    FileSignature("CAB",               ".cab",   b"MSCF",                                  None,                             2 * 1024 * 1024 * 1024),
    FileSignature("ISO",               ".iso",   None,                                     None,                             50 * 1024 * 1024 * 1024),
    FileSignature("DMG",               ".dmg",   b"koly",                                  None,                             50 * 1024 * 1024 * 1024),

    # ==================== 数据库 ====================
    FileSignature("SQLite",            ".sqlite", b"SQLite format 3\x00",                  None,                             4 * 1024 * 1024 * 1024),
    FileSignature("MDB/ACCDB",         ".mdb",   _hex("00 01 00 00"),                     None,                             4 * 1024 * 1024 * 1024),

    # ==================== 邮件 ====================
    FileSignature("PST",               ".pst",   b"!BDN",                                  None,                             50 * 1024 * 1024 * 1024),
    FileSignature("OST",               ".ost",   b"!BDN",                                  None,                             50 * 1024 * 1024 * 1024),
    FileSignature("MSG",               ".msg",   _hex("d0 cf 11 e0 a1 b1 1a e1"),         None,                             500 * 1024 * 1024),

    # ==================== 虚拟磁盘 ====================
    FileSignature("VHD",               ".vhd",   b"conectix",                              None,                             2 * 1024 * 1024 * 1024),
    FileSignature("VMDK",              ".vmdk",  b"KDMV",                                  None,                             2 * 1024 * 1024 * 1024),

    # ==================== 可执行/系统 ====================
    FileSignature("PE-EXE",            ".exe",   b"MZ",                                    None,                             2 * 1024 * 1024 * 1024),
    FileSignature("PE-DLL",            ".dll",   b"MZ",                                    None,                             2 * 1024 * 1024 * 1024),
    FileSignature("MSI",               ".msi",   _hex("d0 cf 11 e0 a1 b1 1a e1"),         None,                             2 * 1024 * 1024 * 1024),

    # ==================== 其他 ====================
    FileSignature("Java-Class",        ".class", b"\xca\xfe\xba\xbe",                     None,                             100 * 1024 * 1024),
    FileSignature("PCAP",              ".pcap",  b"\xd4\xc3\xb2\xa1",                     None,                             4 * 1024 * 1024 * 1024),
    FileSignature("PCAPNG",            ".pcapng", b"\x0a\x0d\x0d\x0a",                    None,                             4 * 1024 * 1024 * 1024),
    FileSignature("SWF",               ".swf",   b"CWS",                                   None,                             100 * 1024 * 1024),
    FileSignature("SWF-2",             ".swf",   b"FWS",                                   None,                             100 * 1024 * 1024),
    FileSignature("TORRENT",           ".torrent", b"d8:",                                  None,                             10 * 1024 * 1024),
    FileSignature("PFX/P12",           ".pfx",   b"\x30\x82",                              None,                             10 * 1024 * 1024),
    FileSignature("TTF",               ".ttf",   b"\x00\x01\x00\x00",                     None,                             50 * 1024 * 1024),
    FileSignature("OTF",               ".otf",   b"OTTO",                                  None,                             50 * 1024 * 1024),
    FileSignature("WOFF",              ".woff",  b"wOFF",                                  None,                             50 * 1024 * 1024),
]
# fmt: on


def get_signatures() -> list[FileSignature]:
    """获取所有文件签名。"""
    return SIGNATURES
