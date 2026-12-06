import json
from functools import cache
import math
import os
import re
import struct
import subprocess
import stat
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "scripts" / "build-horizon-helper.sh"
HELPER = ROOT / ".local" / "development" / "BatchAutoStraighten.lrdevplugin" / "bin" / "horizon-helper"
FIXTURES = ROOT / "tests" / "fixtures" / "horizon"
TOLERANCE_DEG = 0.5


@cache
def _build() -> Path:
    env = os.environ.copy()
    proc = subprocess.run(
        ["bash", str(BUILD)],
        check=False,
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        env=env,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert HELPER.is_file(), HELPER
    assert bool(HELPER.stat().st_mode & stat.S_IXUSR)
    return HELPER


def test_built_helper_targets_the_documented_macos_version():
    result = subprocess.run(['otool', '-l', str(_build())], check=True,
                            capture_output=True, text=True)
    assert re.search(r'\bminos\s+26\.0\b', result.stdout), result.stdout


def _require_absent(payload: dict) -> None:
    assert payload["kind"] == "none"
    assert payload["source"] == "camera_roll"
    assert payload["detail"] == "camera_metadata_unavailable"
    assert "vision_degrees" not in payload


def _run(helper: Path, image: Path, tmp_path: Path, photo_id: str = "t") -> dict:
    output = tmp_path / f"{photo_id}.json"
    proc = subprocess.run(
        [
            str(helper),
            "--id",
            photo_id,
            "--image",
            str(image),
            "--output",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert output.is_file(), proc.stderr or proc.stdout
    payload = json.loads(output.read_text(encoding="utf-8"))
    return payload


def _run_with_original(
    helper: Path,
    image: Path,
    original: Path,
    tmp_path: Path,
    photo_id: str,
) -> dict:
    output = tmp_path / f"{photo_id}.json"
    proc = subprocess.run(
        [
            str(helper),
            "--id",
            photo_id,
            "--image",
            str(image),
            "--original",
            str(original),
            "--output",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert output.is_file(), proc.stderr or proc.stdout
    return json.loads(output.read_text(encoding="utf-8"))


def _canon_level_values(
    encoded_roll_tenths: int, pitch_degrees: float = 0.0, pitch_tenths: int | None = None
) -> bytes:
    values = [0] * 10
    values[4] = encoded_roll_tenths
    values[5] = round(pitch_degrees * 10) % 3600 if pitch_tenths is None else pitch_tenths
    return struct.pack("<10I", *values)


def _synthetic_canon_jpeg(
    encoded_roll_tenths: int, pitch_degrees: float = 0.0, pitch_tenths: int | None = None
) -> bytes:
    # Minimal Exif TIFF: IFD0 -> ExifIFD -> Canon MakerNote -> LevelInfo.
    tiff = bytearray(120)
    struct.pack_into("<2sHI", tiff, 0, b"II", 42, 8)
    struct.pack_into("<H", tiff, 8, 2)
    struct.pack_into("<HHII", tiff, 10, 0x010F, 2, 6, 38)
    struct.pack_into("<HHII", tiff, 22, 0x8769, 4, 1, 44)
    struct.pack_into("<I", tiff, 34, 0)
    tiff[38:44] = b"Canon\0"
    struct.pack_into("<H", tiff, 44, 1)
    struct.pack_into("<HHII", tiff, 46, 0x927C, 7, 58, 62)
    struct.pack_into("<I", tiff, 58, 0)
    struct.pack_into("<H", tiff, 62, 1)
    struct.pack_into("<HHII", tiff, 64, 0x4059, 4, 10, 80)
    struct.pack_into("<I", tiff, 76, 0)
    tiff[80:120] = _canon_level_values(encoded_roll_tenths, pitch_degrees, pitch_tenths)
    payload = b"Exif\0\0" + bytes(tiff)
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload + b"\xff\xd9"


def _synthetic_canon_cr3(encoded_roll_tenths: int) -> bytes:
    # Minimal CR3-compatible BMFF prefix with a CMT3 TIFF maker-note box.
    tiff = bytearray(66)
    struct.pack_into("<2sHI", tiff, 0, b"II", 42, 8)
    struct.pack_into("<H", tiff, 8, 1)
    struct.pack_into("<HHII", tiff, 10, 0x4059, 4, 10, 26)
    struct.pack_into("<I", tiff, 22, 0)
    tiff[26:66] = _canon_level_values(encoded_roll_tenths)
    ftyp = struct.pack(">I4s4sI4s", 20, b"ftyp", b"crx ", 1, b"isom")
    cmt3 = struct.pack(">I4s", len(tiff) + 8, b"CMT3") + bytes(tiff)
    return ftyp + cmt3


def _encrypt_nikon_shot_info(data: bytes, ci: int = 0xC1, cj: int = 0xA7) -> bytes:
    # serial "0" selects ci=0xc1 and shutter count 0 selects cj=0xa7.
    encrypted = bytearray(data)
    ck = 0x60
    for index in range(4, len(encrypted)):
        cj = (cj + ci * ck) & 0xFF
        ck = (ck + 1) & 0xFF
        encrypted[index] ^= cj
    return bytes(encrypted)


def _nikon_orientation_block(
    roll_degrees: float,
    pitch_degrees: float,
    size: int,
    *,
    coherent: bool,
    tail: bytes | None = None,
) -> bytes:
    # Roll, pitch and yaw in 1/65536 degree, then 16 samples per sensor channel.
    block = bytearray(size)
    for index, angle in enumerate((roll_degrees, pitch_degrees, 0.0)):
        struct.pack_into("<I", block, 4 * index, round((angle % 360) * 65536) % (360 * 65536))
    if tail is not None:
        assert len(tail) == size - 12
        block[12:] = tail
        return bytes(block)
    means = (-1000, 25, -60, 2048)
    for channel in range((size - 12) // 32):
        for sample in range(16):
            spread = sample % 3 if coherent else (1500 if sample % 2 else -1500)
            struct.pack_into("<h", block, 12 + 2 * (channel * 16 + sample), means[channel] + spread)
    return bytes(block)


def _nikon_shot_info(
    roll_degrees: float,
    *,
    pitch_degrees: float = 0.0,
    version: bytes = b"0806",
    table_at: int = 0x24,
    count: int = 27,
    slot: int = 23,
    block_size: int = 108,
    second_orientation_slot: int | None = None,
    coherent: bool = True,
    tail: bytes | None = None,
    header_words: dict[int, int] | None = None,
) -> bytes:
    # Decrypted ShotInfo: version, an offset table, then the blocks it lists.
    # Blocks in other slots look like small angles but have other lengths.
    assert len(version) == 4
    header_end = table_at + 4 + 4 * count
    shot = bytearray(header_end)
    shot[:4] = version
    for position, value in (header_words or {}).items():
        struct.pack_into("<I", shot, position, value)
    struct.pack_into("<I", shot, table_at, count)
    orientation = _nikon_orientation_block(
        roll_degrees, pitch_degrees, block_size, coherent=coherent, tail=tail
    )
    blocks = {
        1: struct.pack("<III", 1, 2, 3) + bytes(52),
        2: struct.pack("<III", 5, 6, 7) + bytes(132),
        slot: orientation,
        count - 1: bytes(200),
    }
    if second_orientation_slot is not None:
        blocks[second_orientation_slot] = orientation
    for index in sorted(blocks):
        struct.pack_into("<I", shot, table_at + 4 + 4 * index, len(shot))
        shot += blocks[index]
    return bytes(shot)


def _synthetic_nikon_tiff(
    roll_degrees: float,
    *,
    shutter_mode: int = 16,
    model: bytes = b"NIKON Z 8\0",
    **shot_options,
) -> bytes:
    # Minimal TIFF: IFD0 -> ExifIFD -> Nikon type-2 MakerNote -> ShotInfo.
    shot = _encrypt_nikon_shot_info(_nikon_shot_info(roll_degrees, **shot_options))

    nested = bytearray(64 + len(shot))
    struct.pack_into("<2sHI", nested, 0, b"II", 42, 8)
    struct.pack_into("<H", nested, 8, 4)
    struct.pack_into("<HHI4s", nested, 10, 0x001D, 2, 2, b"0\0\0\0")
    struct.pack_into("<HHII", nested, 22, 0x0034, 3, 1, shutter_mode)
    struct.pack_into("<HHII", nested, 34, 0x0091, 7, len(shot), 64)
    struct.pack_into("<HHII", nested, 46, 0x00A7, 4, 1, 0)
    struct.pack_into("<I", nested, 58, 0)
    nested[64:] = shot
    maker = b"Nikon\0\x02\x11\0\0" + bytes(nested)

    make = b"NIKON CORPORATION\0"
    make_offset = 56
    model_offset = make_offset + len(make)
    exif_offset = model_offset + len(model)
    maker_offset = exif_offset + 18
    tiff = bytearray(maker_offset + len(maker))
    struct.pack_into("<2sHI", tiff, 0, b"II", 42, 8)
    struct.pack_into("<H", tiff, 8, 3)
    struct.pack_into("<HHII", tiff, 10, 0x010F, 2, len(make), make_offset)
    struct.pack_into("<HHII", tiff, 22, 0x0110, 2, len(model), model_offset)
    struct.pack_into("<HHII", tiff, 34, 0x8769, 4, 1, exif_offset)
    struct.pack_into("<I", tiff, 46, 0)
    tiff[make_offset : make_offset + len(make)] = make
    tiff[model_offset : model_offset + len(model)] = model
    struct.pack_into("<H", tiff, exif_offset, 1)
    struct.pack_into(
        "<HHII", tiff, exif_offset + 2, 0x927C, 7, len(maker), maker_offset
    )
    struct.pack_into("<I", tiff, exif_offset + 14, 0)
    tiff[maker_offset:] = maker
    return bytes(tiff)


def _synthetic_nikon_jpeg(*args, **kwargs) -> bytes:
    payload = b"Exif\0\0" + _synthetic_nikon_tiff(*args, **kwargs)
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload + b"\xff\xd9"


def _synthetic_ricoh_tiff(
    roll_degrees: float,
    *,
    model: bytes = b"RICOH GR IV\0",
    dng_private: bool = False,
    orientation: int = 0,
    pitch_degrees: float = 0.0,
) -> bytes:
    # Minimal TIFF: IFD0 -> ExifIFD -> RICOH/Pentax MakerNote -> LevelInfo.
    encoded_roll = round(-roll_degrees * 2)
    assert -128 <= encoded_roll <= 127
    level = bytearray(19)
    struct.pack_into("<Bbb", level, 0, orientation, encoded_roll, round(-pitch_degrees * 2))

    maker = bytearray(26 + len(level))
    maker[:8] = b"RICOH\0II"
    struct.pack_into("<H", maker, 8, 1)
    struct.pack_into("<HHII", maker, 10, 0x022B, 7, len(level), 26)
    struct.pack_into("<I", maker, 22, 0)
    maker[26:] = level

    make = b"RICOH IMAGING COMPANY, LTD.\0"
    make_offset = 56
    model_offset = make_offset + len(make)
    exif_offset = model_offset + len(model)
    maker_offset = exif_offset + 18
    tiff = bytearray(maker_offset + len(maker))
    struct.pack_into("<2sHI", tiff, 0, b"II", 42, 8)
    struct.pack_into("<H", tiff, 8, 3)
    struct.pack_into("<HHII", tiff, 10, 0x010F, 2, len(make), make_offset)
    struct.pack_into("<HHII", tiff, 22, 0x0110, 2, len(model), model_offset)
    if dng_private:
        struct.pack_into("<HHII", tiff, 34, 0xC634, 1, len(maker), maker_offset)
    else:
        struct.pack_into("<HHII", tiff, 34, 0x8769, 4, 1, exif_offset)
    struct.pack_into("<I", tiff, 46, 0)
    tiff[make_offset : make_offset + len(make)] = make
    tiff[model_offset : model_offset + len(model)] = model
    if not dng_private:
        struct.pack_into("<H", tiff, exif_offset, 1)
        struct.pack_into(
            "<HHII", tiff, exif_offset + 2, 0x927C, 7, len(maker), maker_offset
        )
        struct.pack_into("<I", tiff, exif_offset + 14, 0)
    tiff[maker_offset:] = maker
    return bytes(tiff)


def _synthetic_ricoh_jpeg(*args, **kwargs) -> bytes:
    payload = b"Exif\0\0" + _synthetic_ricoh_tiff(*args, **kwargs)
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload + b"\xff\xd9"


def _synthetic_maker_tiff(
    make: bytes,
    model: bytes,
    maker_builder,
    *,
    signature: bytes = b"II*\0",
    dng_private: bool = False,
) -> bytes:
    assert len(signature) == 4
    make_offset = 56
    model_offset = make_offset + len(make)
    exif_offset = model_offset + len(model)
    maker_offset = exif_offset + (0 if dng_private else 18)
    maker = maker_builder(maker_offset)
    tiff = bytearray(maker_offset + len(maker))
    tiff[:4] = signature
    struct.pack_into("<I", tiff, 4, 8)
    struct.pack_into("<H", tiff, 8, 3)
    struct.pack_into("<HHII", tiff, 10, 0x010F, 2, len(make), make_offset)
    struct.pack_into("<HHII", tiff, 22, 0x0110, 2, len(model), model_offset)
    if dng_private:
        struct.pack_into("<HHII", tiff, 34, 0xC634, 1, len(maker), maker_offset)
    else:
        struct.pack_into("<HHII", tiff, 34, 0x8769, 4, 1, exif_offset)
        struct.pack_into("<H", tiff, exif_offset, 1)
        struct.pack_into(
            "<HHII", tiff, exif_offset + 2, 0x927C, 7, len(maker), maker_offset
        )
        struct.pack_into("<I", tiff, exif_offset + 14, 0)
    struct.pack_into("<I", tiff, 46, 0)
    tiff[make_offset : make_offset + len(make)] = make
    tiff[model_offset : model_offset + len(model)] = model
    tiff[maker_offset:] = maker
    return bytes(tiff)


def _as_jpeg(tiff: bytes) -> bytes:
    payload = b"Exif\0\0" + tiff
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload + b"\xff\xd9"


def _synthetic_apple_tiff(
    roll_degrees: float,
    *,
    orientation: int = 1,
    screen_projection: float = 0.98,
) -> bytes:
    orientation_correction = {1: 0.0, 3: 180.0, 6: 90.0, 8: -90.0}[
        orientation
    ]
    raw_angle = math.radians(roll_degrees - orientation_correction)
    x = -screen_projection * math.cos(raw_angle)
    y = screen_projection * math.sin(raw_angle)
    z = math.sqrt(max(0.0, 1.0 - screen_projection * screen_projection))

    maker = bytearray(56)
    maker[:14] = b"Apple iOS\0\0\1MM"
    struct.pack_into(">H", maker, 14, 1)
    struct.pack_into(">HHII", maker, 16, 0x0008, 10, 3, 32)
    struct.pack_into(">I", maker, 28, 0)
    for index, value in enumerate((x, y, z)):
        struct.pack_into(">ii", maker, 32 + index * 8, round(value * 1_000_000), 1_000_000)

    make = b"Apple\0"
    model = b"iPhone 15 Pro\0"
    make_offset = 64
    model_offset = make_offset + len(make)
    exif_offset = model_offset + len(model)
    maker_offset = exif_offset + 18
    tiff = bytearray(maker_offset + len(maker))
    struct.pack_into("<2sHI", tiff, 0, b"II", 42, 8)
    struct.pack_into("<H", tiff, 8, 4)
    struct.pack_into("<HHII", tiff, 10, 0x010F, 2, len(make), make_offset)
    struct.pack_into("<HHII", tiff, 22, 0x0110, 2, len(model), model_offset)
    struct.pack_into("<HHI", tiff, 34, 0x0112, 3, 1)
    struct.pack_into("<H", tiff, 42, orientation)
    struct.pack_into("<HHII", tiff, 46, 0x8769, 4, 1, exif_offset)
    struct.pack_into("<I", tiff, 58, 0)
    tiff[make_offset : make_offset + len(make)] = make
    tiff[model_offset : model_offset + len(model)] = model
    struct.pack_into("<H", tiff, exif_offset, 1)
    struct.pack_into(
        "<HHII", tiff, exif_offset + 2, 0x927C, 7, len(maker), maker_offset
    )
    struct.pack_into("<I", tiff, exif_offset + 14, 0)
    tiff[maker_offset:] = maker
    return bytes(tiff)


def _synthetic_panasonic_tiff(
    roll_degrees: float,
    *,
    rw2: bool = False,
    leica: bool = False,
    pitch_degrees: float | None = None,
) -> bytes:
    def maker_builder(_maker_offset: int) -> bytes:
        header = b"LEICA\0\0\0" if leica else b"Panasonic\0\0\0"
        ifd_offset = len(header)
        entries = [(0x0090, round(roll_degrees * 10))]
        if pitch_degrees is not None:
            entries.append((0x0091, round(-pitch_degrees * 10)))
        maker = bytearray(ifd_offset + 6 + 12 * len(entries))
        maker[:ifd_offset] = header
        struct.pack_into("<H", maker, ifd_offset, len(entries))
        for index, (tag, value) in enumerate(entries):
            struct.pack_into("<HHIhxx", maker, ifd_offset + 2 + 12 * index, tag, 3, 1, value)
        struct.pack_into("<I", maker, ifd_offset + 2 + 12 * len(entries), 0)
        return bytes(maker)

    return _synthetic_maker_tiff(
        b"LEICA CAMERA AG\0" if leica else b"Panasonic\0",
        b"LEICA Q3\0" if leica else b"DC-G9\0",
        maker_builder,
        signature=b"IIU\0" if rw2 else b"II*\0",
    )


def _synthetic_olympus_tiff(
    roll_degrees: float,
    *,
    orf: bool = False,
    valid: int = 1,
    pitch_degrees: float | None = None,
) -> bytes:
    def maker_builder(_maker_offset: int) -> bytes:
        entries = [(0x0903, round(-roll_degrees * 10))]
        if pitch_degrees is not None:
            entries.append((0x0904, round(pitch_degrees * 10)))
        maker = bytearray(38 + 12 * len(entries))
        maker[:12] = b"OLYMPUS\0II\x03\0"
        struct.pack_into("<H", maker, 12, 1)
        struct.pack_into("<HHII", maker, 14, 0x2020, 13, 1, 32)
        struct.pack_into("<I", maker, 26, 0)
        struct.pack_into("<H", maker, 32, len(entries))
        for index, (tag, value) in enumerate(entries):
            struct.pack_into("<HHIhh", maker, 34 + 12 * index, tag, 8, 2, value, valid)
        struct.pack_into("<I", maker, 34 + 12 * len(entries), 0)
        return bytes(maker)

    return _synthetic_maker_tiff(
        b"OLYMPUS CORPORATION\0",
        b"E-M1MarkIII\0",
        maker_builder,
        signature=b"IIRO" if orf else b"II*\0",
    )


def _synthetic_fuji_tiff(roll_degrees: float) -> bytes:
    def maker_builder(_maker_offset: int) -> bytes:
        maker = bytearray(38)
        maker[:8] = b"FUJIFILM"
        struct.pack_into("<I", maker, 8, 12)
        struct.pack_into("<H", maker, 12, 1)
        struct.pack_into("<HHII", maker, 14, 0x144D, 10, 1, 30)
        struct.pack_into("<I", maker, 26, 0)
        struct.pack_into("<ii", maker, 30, round(roll_degrees * 10), 10)
        return bytes(maker)

    return _synthetic_maker_tiff(
        b"FUJIFILM\0", b"X-T5\0", maker_builder
    )


def _synthetic_fuji_raf(roll_degrees: float) -> bytes:
    jpeg = _as_jpeg(_synthetic_fuji_tiff(roll_degrees))
    header = bytearray(0x94)
    header[:16] = b"FUJIFILMCCD-RAW"
    struct.pack_into(">II", header, 0x54, len(header), len(jpeg))
    return bytes(header) + jpeg


def _synthetic_pentax_tiff(
    roll_degrees: float,
    *,
    dng_private: bool,
    k3iii: bool = False,
    make: bytes | None = None,
    model: bytes | None = None,
    orientation: int | None = None,
    pitch_degrees: float = 0.0,
) -> bytes:
    model = model or (b"PENTAX K-3 Mark III\0" if k3iii else b"PENTAX K-5\0")

    def maker_builder(maker_offset: int) -> bytes:
        level = bytearray(19)
        if k3iii:
            # Byte 1 is the camera orientation: 0 horizontal, 4 up, 5 down.
            struct.pack_into(">Bxhh", level, 1, orientation or 0,
                             round(-roll_degrees * 2), round(-pitch_degrees * 2))
        else:
            # Byte 0 is the level orientation: 1 horizontal, 13 up, 14 down.
            struct.pack_into("Bbb", level, 0, 1 if orientation is None else orientation,
                             round(-roll_degrees * 2), round(-pitch_degrees * 2))
        if dng_private:
            maker = bytearray(30 + len(level))
            maker[:10] = b"PENTAX \0MM"
            struct.pack_into(">H", maker, 10, 1)
            struct.pack_into(">HHII", maker, 12, 0x022B, 7, len(level), 30)
            struct.pack_into(">I", maker, 24, 0)
            maker[30:] = level
        else:
            maker = bytearray(24 + len(level))
            maker[:6] = b"AOC\0MM"
            struct.pack_into(">H", maker, 6, 1)
            struct.pack_into(
                ">HHII", maker, 8, 0x022B, 7, len(level), maker_offset + 24
            )
            struct.pack_into(">I", maker, 20, 0)
            maker[24:] = level
        return bytes(maker)

    return _synthetic_maker_tiff(
        make or (b"RICOH IMAGING COMPANY, LTD.\0" if k3iii else b"PENTAX Corporation\0"),
        model,
        maker_builder,
        dng_private=dng_private,
    )


def test_images_without_metadata_do_not_infer_horizons(tmp_path: Path):
    helper = _build()
    for name in ("horizon-3.png", "horizon--3.png", "horizon-8.png", "horizon--8.png"):
        payload = _run(helper, FIXTURES / name, tmp_path, name)
        assert payload["id"] == name
        _require_absent(payload)


def test_blank_is_none_or_error_not_a_large_angle(tmp_path: Path):
    helper = _build()
    payload = _run(helper, FIXTURES / "blank.png", tmp_path, "blank")
    assert payload["kind"] in {"none", "error"}


def test_metadata_absence_does_not_require_decoding_preview(tmp_path: Path):
    helper = _build()
    for name in ("junk.bin", "missing.png"):
        if name == "junk.bin":
            (tmp_path / name).write_bytes(b"not-an-image")
        _require_absent(_run(helper, tmp_path / name, tmp_path, name))


def test_usage_nonzero_without_output(tmp_path: Path):
    helper = _build()
    proc = subprocess.run([str(helper)], check=False, capture_output=True, text=True)
    assert proc.returncode != 0
    assert "usage:" in proc.stderr


def test_runtime_metadata_reader_has_no_external_process_dependency():
    source = (ROOT / "src" / "native" / "HorizonHelper.swift").read_text(encoding="utf-8")
    source += (ROOT / "src" / "native" / "CameraRoll.swift").read_text(encoding="utf-8")
    assert "Process(" not in source
    assert "exiftool" not in source.lower()


def test_original_without_roll_reports_absent_metadata(tmp_path: Path):
    helper = _build()
    payload = _run(helper, FIXTURES / "horizon-3.png", tmp_path, "orig")
    _require_absent(payload)
    output = tmp_path / "with-original.json"
    proc = subprocess.run(
        [
            str(helper),
            "--id",
            "orig",
            "--image",
            str(FIXTURES / "horizon-3.png"),
            "--original",
            str(FIXTURES / "horizon-3.png"),
            "--output",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert output.is_file(), proc.stderr or proc.stdout
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["schema"] == "batch-auto-straighten.horizon.v2"
    _require_absent(payload)


@pytest.mark.parametrize(
    ("suffix", "contents", "expected"),
    [
        ("jpg", _synthetic_canon_jpeg(7), -0.7),
        ("cr3", _synthetic_canon_cr3(3595), 0.5),
    ],
)
def test_reads_canon_roll_without_external_tool(
    tmp_path: Path,
    suffix: str,
    contents: bytes,
    expected: float,
):
    helper = _build()
    original = tmp_path / f"original.{suffix}"
    original.write_bytes(contents)
    payload = _run_with_original(
        helper,
        FIXTURES / "horizon-3.png",
        original,
        tmp_path,
        f"canon-{suffix}",
    )
    assert payload["kind"] == "horizon"
    assert payload["source"] == "camera_roll"
    assert payload["make"] == "Canon"
    assert float(payload["roll_degrees"]) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("suffix", "contents"),
    [
        ("jpg", _synthetic_nikon_jpeg(-0.575)),
        ("nef", _synthetic_nikon_tiff(-0.575)),
    ],
)
def test_reads_nikon_z_roll_without_external_tool(
    tmp_path: Path,
    suffix: str,
    contents: bytes,
):
    helper = _build()
    original = tmp_path / f"original.{suffix}"
    original.write_bytes(contents)
    payload = _run_with_original(
        helper,
        FIXTURES / "horizon-3.png",
        original,
        tmp_path,
        f"nikon-{suffix}",
    )
    assert payload["kind"] == "horizon"
    assert payload["source"] == "camera_roll"
    assert payload["make"] == "Nikon"
    assert float(payload["roll_degrees"]) == pytest.approx(-0.575, abs=2e-5)


@pytest.mark.parametrize(
    ("suffix", "contents", "expected"),
    [
        ("jpg", _synthetic_ricoh_jpeg(-1.5), -1.5),
        (
            "dng",
            _synthetic_ricoh_tiff(
                2.0, model=b"RICOH GR IIIx\0", dng_private=True
            ),
            2.0,
        ),
    ],
)
def test_reads_ricoh_gr_roll_without_external_tool(
    tmp_path: Path,
    suffix: str,
    contents: bytes,
    expected: float,
):
    helper = _build()
    original = tmp_path / f"original.{suffix}"
    original.write_bytes(contents)
    payload = _run_with_original(
        helper,
        FIXTURES / "horizon-3.png",
        original,
        tmp_path,
        f"ricoh-{suffix}",
    )
    assert payload["kind"] == "horizon"
    assert payload["source"] == "camera_roll"
    assert payload["make"] == "Ricoh"
    assert float(payload["roll_degrees"]) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("suffix", "contents", "expected_make"),
    [
        ("jpg", _as_jpeg(_synthetic_panasonic_tiff(-1.7)), "Panasonic"),
        ("rw2", _synthetic_panasonic_tiff(-1.7, rw2=True), "Panasonic"),
        (
            "jpg",
            _as_jpeg(_synthetic_panasonic_tiff(-1.7, leica=True)),
            "Leica",
        ),
    ],
)
def test_reads_panasonic_roll_without_external_tool(
    tmp_path: Path,
    suffix: str,
    contents: bytes,
    expected_make: str,
):
    helper = _build()
    original = tmp_path / f"original.{suffix}"
    original.write_bytes(contents)
    payload = _run_with_original(
        helper,
        FIXTURES / "horizon-3.png",
        original,
        tmp_path,
        f"panasonic-{suffix}",
    )
    assert payload["kind"] == "horizon"
    assert payload["source"] == "camera_roll"
    assert payload["make"] == expected_make
    assert float(payload["roll_degrees"]) == pytest.approx(-1.7)


@pytest.mark.parametrize(
    ("suffix", "contents"),
    [
        ("jpg", _as_jpeg(_synthetic_olympus_tiff(-0.4))),
        ("orf", _synthetic_olympus_tiff(-0.4, orf=True)),
    ],
)
def test_reads_olympus_roll_without_external_tool(
    tmp_path: Path,
    suffix: str,
    contents: bytes,
):
    helper = _build()
    original = tmp_path / f"original.{suffix}"
    original.write_bytes(contents)
    payload = _run_with_original(
        helper,
        FIXTURES / "horizon-3.png",
        original,
        tmp_path,
        f"olympus-{suffix}",
    )
    assert payload["kind"] == "horizon"
    assert payload["source"] == "camera_roll"
    assert payload["make"] == "Olympus"
    assert float(payload["roll_degrees"]) == pytest.approx(-0.4)


@pytest.mark.parametrize(
    ("suffix", "contents"),
    [
        ("jpg", _as_jpeg(_synthetic_fuji_tiff(2.5))),
        ("raf", _synthetic_fuji_raf(2.5)),
    ],
)
def test_reads_fuji_roll_without_external_tool(
    tmp_path: Path,
    suffix: str,
    contents: bytes,
):
    helper = _build()
    original = tmp_path / f"original.{suffix}"
    original.write_bytes(contents)
    payload = _run_with_original(
        helper,
        FIXTURES / "horizon-3.png",
        original,
        tmp_path,
        f"fuji-{suffix}",
    )
    assert payload["kind"] == "horizon"
    assert payload["source"] == "camera_roll"
    assert payload["make"] == "Fujifilm"
    assert float(payload["roll_degrees"]) == pytest.approx(2.5)


@pytest.mark.parametrize(
    ("suffix", "contents", "expected"),
    [
        ("jpg", _as_jpeg(_synthetic_pentax_tiff(1.5, dng_private=False)), 1.5),
        ("dng", _synthetic_pentax_tiff(-2.0, dng_private=True), -2.0),
        (
            "dng",
            _synthetic_pentax_tiff(2.5, dng_private=True, k3iii=True),
            2.5,
        ),
    ],
)
def test_reads_pentax_roll_without_external_tool(
    tmp_path: Path,
    suffix: str,
    contents: bytes,
    expected: float,
):
    helper = _build()
    original = tmp_path / f"original-{expected}.{suffix}"
    original.write_bytes(contents)
    payload = _run_with_original(
        helper,
        FIXTURES / "horizon-3.png",
        original,
        tmp_path,
        f"pentax-{suffix}-{expected}",
    )
    assert payload["kind"] == "horizon"
    assert payload["source"] == "camera_roll"
    assert payload["make"] == "Pentax"
    assert float(payload["roll_degrees"]) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("orientation", "expected"),
    [
        (1, 5.5),
        (3, -2.25),
        (6, 3.75),
        (8, -4.5),
    ],
)
def test_reads_apple_acceleration_without_external_tool(
    tmp_path: Path,
    orientation: int,
    expected: float,
):
    helper = _build()
    original = tmp_path / f"iphone-{orientation}.dng"
    original.write_bytes(_synthetic_apple_tiff(expected, orientation=orientation))
    payload = _run_with_original(
        helper,
        FIXTURES / "horizon-3.png",
        original,
        tmp_path,
        f"apple-{orientation}",
    )
    assert payload["kind"] == "horizon"
    assert payload["source"] == "camera_roll"
    assert payload["make"] == "Apple"
    assert float(payload["roll_degrees"]) == pytest.approx(expected, abs=1e-4)


@pytest.mark.parametrize(
    ("roll_degrees", "screen_projection"),
    [(46.0, 0.98)],
)
def test_unsafe_apple_acceleration_reports_absent_metadata(
    tmp_path: Path,
    roll_degrees: float,
    screen_projection: float,
):
    helper = _build()
    original = tmp_path / "iphone-flat.dng"
    original.write_bytes(
        _synthetic_apple_tiff(
            roll_degrees,
            orientation=1,
            screen_projection=screen_projection,
        )
    )
    payload = _run_with_original(
        helper,
        tmp_path / "missing-preview.png",
        original,
        tmp_path,
        "apple-flat",
    )
    _require_absent(payload)


@pytest.mark.parametrize(
    "contents",
    [
        _synthetic_olympus_tiff(1.0, orf=True, valid=0),
        _as_jpeg(_synthetic_fuji_tiff(0.0)),
    ],
)
def test_missing_vendor_roll_reports_absent_metadata(
    tmp_path: Path,
    contents: bytes,
):
    helper = _build()
    original = tmp_path / "missing-roll.bin"
    original.write_bytes(contents)
    payload = _run_with_original(
        helper,
        FIXTURES / "horizon-3.png",
        original,
        tmp_path,
        "missing-vendor-roll",
    )
    _require_absent(payload)
    _require_absent(payload)


def _read_original(tmp_path: Path, name: str, contents: bytes) -> dict:
    original = tmp_path / name
    original.write_bytes(contents)
    return _run_with_original(
        _build(), FIXTURES / "horizon-3.png", original, tmp_path, Path(name).stem
    )


def _require_vertical(payload: dict) -> None:
    assert payload["kind"] == "none"
    assert payload["source"] == "camera_roll"
    assert payload["detail"] == "camera_level_vertical"


# The reader looks for the roll block by structure, not by camera model or
# ShotInfo version: offset table at 0x0c or 0x24, then one 108- or 140-byte
# block that starts with three angles and carries coherent sensor samples.
@pytest.mark.parametrize(
    ("model", "layout"),
    [
        (b"NIKON D5\0", dict(version=b"0238", table_at=0x0C, count=40, slot=36)),
        (b"NIKON D810\0", dict(version=b"0233", table_at=0x0C, count=33, slot=29, block_size=140)),
        (b"NIKON D6\0", dict(version=b"0246", table_at=0x24, count=32, slot=29)),
        (b"NIKON Z 99\0", dict(version=b"0899", table_at=0x24, count=30, slot=26)),
    ],
)
def test_reads_nikon_roll_by_structure_for_any_body(tmp_path: Path, model: bytes, layout: dict):
    payload = _read_original(
        tmp_path, "nikon.nef", _synthetic_nikon_tiff(-0.575, model=model, **layout)
    )
    assert payload["kind"] == "horizon"
    assert payload["make"] == "Nikon"
    assert float(payload["roll_degrees"]) == pytest.approx(-0.575, abs=2e-5)


@pytest.mark.parametrize(
    "contents",
    [
        _synthetic_nikon_jpeg(0.5, shutter_mode=96),
        _synthetic_nikon_jpeg(0.5, second_orientation_slot=10),
        _synthetic_nikon_jpeg(0.5, coherent=False),
        _synthetic_nikon_jpeg(0.5, block_size=100),
        _synthetic_nikon_jpeg(2.0, tail=b"\xff" * 96),
        _synthetic_nikon_jpeg(2.0, tail=bytes(96)),
        _synthetic_nikon_jpeg(2.0, tail=b"\x7f" * 96),
    ],
    ids=[
        "shutter-mode-96",
        "two-candidates",
        "incoherent-samples",
        "no-roll-block",
        "filler-samples",
        "empty-samples",
        "constant-samples",
    ],
)
def test_unreadable_nikon_metadata_reports_absent_metadata(tmp_path: Path, contents: bytes):
    _require_absent(_read_original(tmp_path, "unreadable-nikon.jpg", contents))


# Other header values can look like a table at 0x0c; one orientation block decides.
def test_reads_nikon_roll_when_header_resembles_a_second_table(tmp_path: Path):
    contents = _synthetic_nikon_jpeg(1.25, header_words={0x0C: 1, 0x10: 0x24})
    payload = _read_original(tmp_path, "nikon-header.jpg", contents)
    assert payload["kind"] == "horizon"
    assert float(payload["roll_degrees"]) == pytest.approx(1.25, abs=2e-5)


# A level camera can record zero for roll, pitch and yaw alike.
def test_reads_nikon_level_camera_as_zero_roll(tmp_path: Path):
    payload = _read_original(tmp_path, "level-nikon.jpg", _synthetic_nikon_jpeg(0.0))
    assert payload["kind"] == "horizon"
    assert payload["make"] == "Nikon"
    assert float(payload["roll_degrees"]) == 0.0


def test_reads_ricoh_level_for_any_model(tmp_path: Path):
    payload = _read_original(
        tmp_path, "ricoh.jpg", _synthetic_ricoh_jpeg(-1.5, model=b"GR DIGITAL 2\0")
    )
    assert payload["kind"] == "horizon"
    assert payload["make"] == "Ricoh"
    assert float(payload["roll_degrees"]) == pytest.approx(-1.5)


def test_reads_pentax_level_for_any_model(tmp_path: Path):
    contents = _synthetic_pentax_tiff(
        1.5, dng_private=True, make=b"RICOH IMAGING COMPANY, LTD.\0", model=b"PENTAX K-9\0"
    )
    payload = _read_original(tmp_path, "pentax.dng", contents)
    assert payload["kind"] == "horizon"
    assert payload["make"] == "Pentax"
    assert float(payload["roll_degrees"]) == pytest.approx(1.5)


# Roll about the lens axis is undefined when the camera points up or down.
@pytest.mark.parametrize(
    "contents",
    [
        _synthetic_nikon_tiff(2.0, pitch_degrees=-89.5),
        _synthetic_nikon_tiff(2.0, pitch_degrees=61.0, version=b"0238", table_at=0x0C, count=40, slot=36),
        _synthetic_canon_jpeg(20, pitch_degrees=75.0),
        _synthetic_canon_jpeg(20, pitch_degrees=-75.0),
        _synthetic_olympus_tiff(1.0, pitch_degrees=70.0),
        _synthetic_panasonic_tiff(1.0, pitch_degrees=-80.0),
        _synthetic_pentax_tiff(1.0, dng_private=True, pitch_degrees=62.0),
        _synthetic_pentax_tiff(1.0, dng_private=True, orientation=13),
        _synthetic_pentax_tiff(1.0, dng_private=True, orientation=14),
        _synthetic_pentax_tiff(1.0, dng_private=True, k3iii=True, orientation=4),
        _synthetic_pentax_tiff(1.0, dng_private=True, k3iii=True, pitch_degrees=-70.0),
        _synthetic_ricoh_jpeg(1.0, orientation=13),
        _synthetic_ricoh_jpeg(1.0, pitch_degrees=-62.0),
        _synthetic_apple_tiff(2.0, orientation=1, screen_projection=0.1),
    ],
    ids=["nikon-down", "nikon-dslr-up", "canon-up", "canon-down", "olympus", "panasonic",
         "pentax-pitch", "pentax-up", "pentax-down", "k3iii-up", "k3iii-pitch",
         "ricoh-up", "ricoh-pitch", "apple"],
)
def test_camera_pointing_up_or_down_reports_vertical(tmp_path: Path, contents: bytes):
    _require_vertical(_read_original(tmp_path, "vertical.tif", contents))


@pytest.mark.parametrize(
    ("contents", "expected"),
    [
        (_synthetic_nikon_tiff(2.0, pitch_degrees=-59.0), 2.0),
        (_synthetic_canon_jpeg(20, pitch_degrees=59.0), -2.0),
        (_synthetic_olympus_tiff(2.0, pitch_degrees=-59.0), 2.0),
        (_synthetic_panasonic_tiff(2.0, pitch_degrees=59.0), 2.0),
        (_synthetic_pentax_tiff(2.0, dng_private=True, pitch_degrees=-59.0), 2.0),
    ],
    ids=["nikon", "canon", "olympus", "panasonic", "pentax"],
)
def test_steep_but_usable_pitch_keeps_camera_roll(tmp_path: Path, contents: bytes, expected: float):
    payload = _read_original(tmp_path, "steep.tif", contents)
    assert payload["kind"] == "horizon"
    assert float(payload["roll_degrees"]) == pytest.approx(expected, abs=1e-4)


# A pitch no camera can report is corrupt data, not a camera pointing up or down.
@pytest.mark.parametrize(
    "contents",
    [
        _synthetic_panasonic_tiff(1.0, pitch_degrees=3000.0),
        _synthetic_canon_jpeg(20, pitch_tenths=50000),
    ],
    ids=["panasonic", "canon"],
)
def test_impossible_pitch_reports_absent_metadata(tmp_path: Path, contents: bytes):
    _require_absent(_read_original(tmp_path, "corrupt-pitch.tif", contents))


def test_malformed_canon_metadata_reports_absent_metadata(tmp_path: Path):
    helper = _build()
    original = tmp_path / "truncated.jpg"
    original.write_bytes(_synthetic_canon_jpeg(7)[:-35])
    payload = _run_with_original(
        helper,
        FIXTURES / "horizon-3.png",
        original,
        tmp_path,
        "truncated",
    )
    _require_absent(payload)
    _require_absent(payload)


def test_output_cannot_overwrite_preview_or_original(tmp_path):
    helper = _build()
    image = tmp_path / 'image.png'
    original = tmp_path / 'original.jpg'
    image.write_bytes(b'input bytes must remain unchanged')
    original.write_bytes(_synthetic_canon_jpeg(7))
    before = {p: p.read_bytes() for p in (image, original)}
    symlink = tmp_path / 'linked.png'
    symlink.symlink_to(image)
    hardlink = tmp_path / 'hardlinked.png'
    os.link(image, hardlink)
    for output in (image, original, symlink, hardlink):
        for extra in ([], ['--preview-degrees', '2']):
            proc = subprocess.run([str(helper), '--id', 'guard', '--image', str(image),
                                   '--original', str(original), '--output', str(output), *extra],
                                  capture_output=True, text=True, timeout=20)
            assert proc.returncode == 2
            assert 'must not overwrite' in proc.stderr
            for path, data in before.items():
                assert path.read_bytes() == data


@pytest.mark.parametrize("angle", [-2.5, 0, 2.5])
@pytest.mark.parametrize("suffix", ["jpg", "pef", "dng"])
def test_ricoh_pentax_k3iii_formats(tmp_path, angle, suffix):
    contents = _synthetic_pentax_tiff(angle, dng_private=suffix == "dng", k3iii=True)
    if suffix == "jpg":
        contents = _as_jpeg(contents)
    test_reads_pentax_roll_without_external_tool(tmp_path, suffix, contents, angle)


def test_ricoh_pentax_rejects_unknown_format(tmp_path):
    contents = _synthetic_pentax_tiff(2.5, dng_private=True, k3iii=True)
    contents = contents.replace(b"PENTAX \0MM", b"BROKEN \0MM")
    original = tmp_path / "invalid.dng"
    original.write_bytes(contents)
    _require_absent(_run_with_original(_build(), FIXTURES / "horizon-3.png", original, tmp_path, "invalid"))


@pytest.mark.parametrize('field,value', [('count', 5), ('count', 18), ('count', 37),
                                         ('type', 2), ('offset', 40), ('offset', 121)])
def test_canon_declared_maker_bounds(tmp_path, field, value):
    data = bytearray(_synthetic_canon_jpeg(7))
    # JPEG APP1 wrapper plus Exif signature precedes TIFF by 12 bytes.
    if field == 'count':
        struct.pack_into('<I', data, 12 + 50, value)
    elif field == 'type':
        struct.pack_into('<H', data, 12 + 48, value)
    else:
        struct.pack_into('<I', data, 12 + 72, value)
    original = tmp_path / 'invalid.jpg'
    original.write_bytes(data)
    payload = _run_with_original(_build(), FIXTURES / 'horizon-3.png', original, tmp_path, 'bounds')
    _require_absent(payload)
