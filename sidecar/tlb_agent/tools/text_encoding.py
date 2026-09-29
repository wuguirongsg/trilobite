"""Read text without guessing legacy encodings or silently replacing bytes."""

import codecs


def decode_text(raw: bytes, encoding: str = "auto") -> tuple[str, str]:
    selected = encoding.strip().lower()
    allowed = {"auto", "utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "gbk", "gb18030"}
    if selected not in allowed:
        raise ValueError("unsupported encoding: " + ", ".join(sorted(allowed)))
    if selected == "auto":
        selected = "utf-16" if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
    try:
        text = raw.decode(selected)
    except UnicodeError as error:
        raise ValueError(
            f"not utf-8 / text decoding failed ({selected})：可显式指定 encoding='gbk'、"
            "'gb18030' 或 'utf-16-le'；不自动猜测/替换坏字节，图片/文档使用对应工具。"
        ) from error
    if "\x00" in text:
        raise ValueError("not utf-8 text：检测到 NUL/二进制或未声明编码，请显式指定正确 encoding。")
    return text, selected
