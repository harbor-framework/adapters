"""Static prompt helpers adapted from Noelo-Lab/decbench (MIT), ae070b885b4e.
Keep in sync with utils/binfmt.py and decompilers/llm_dec.py.
"""

import struct
from dataclasses import dataclass
from pathlib import Path

_ELF_MACHINES = {
    0x28: "arm",
    0xB7: "aarch64",
    0x3E: "x86-64",
    0x03: "x86",
    0xF3: "riscv",
    0x08: "mips",
    0x14: "ppc",
    0x15: "ppc64",
}
_PE_MACHINES = {
    0x14C: "x86",
    0x8664: "x86-64",
    0xAA64: "aarch64",
    0x1C0: "arm",
    0x1C2: "arm",
    0x1C4: "arm",
}


@dataclass
class BinInfo:
    fmt: str
    arch: str
    bits: int


def detect(path: Path) -> BinInfo | None:
    """Detect (format, arch, bits) of a linked binary, or None if unrecognized."""
    try:
        with open(path, "rb") as f:
            head = f.read(2)
            if head == b"\x7fE":
                f.seek(0)
                if f.read(4) != b"\x7fELF":
                    return None
                f.seek(18)
                arch = _ELF_MACHINES.get(struct.unpack("<H", f.read(2))[0], "other")
                bits = 64 if arch in ("x86-64", "aarch64", "ppc64") else 32
                return BinInfo("elf", arch, bits)
            if head == b"MZ":
                f.seek(0x3C)
                pe_off = struct.unpack("<I", f.read(4))[0]
                f.seek(pe_off)
                if f.read(4) != b"PE\x00\x00":
                    return None
                arch = _PE_MACHINES.get(struct.unpack("<H", f.read(2))[0], "other")
                bits = 64 if arch in ("x86-64", "aarch64") else 32
                return BinInfo("pe", arch, bits)
    except (OSError, struct.error):
        return None
    return None


def capstone_arch_mode(
    info: BinInfo, thumb: bool = False, mclass: bool = False
) -> tuple[int, int] | None:
    """Return (capstone_arch, capstone_mode) for this binary, or None."""
    import capstone

    if info.arch in ("x86", "x86-64"):
        mode = capstone.CS_MODE_64 if info.bits == 64 else capstone.CS_MODE_32
        return capstone.CS_ARCH_X86, mode
    if info.arch == "arm":
        mode = capstone.CS_MODE_THUMB if thumb else capstone.CS_MODE_ARM
        if thumb and mclass:
            mode |= capstone.CS_MODE_MCLASS
        return capstone.CS_ARCH_ARM, mode
    if info.arch == "aarch64":
        return capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM
    return None


def elf_is_arm_mclass(path: Path) -> bool:
    """Return whether an ARM ELF declares the microcontroller architecture profile."""
    try:
        from elftools.elf.elffile import ELFFile

        with path.open("rb") as stream:
            elf = ELFFile(stream)
            if elf.header["e_machine"] != "EM_ARM":
                return False
            section = elf.get_section_by_name(".ARM.attributes")
            from elftools.elf.sections import ARMAttributesSection

            if not isinstance(section, ARMAttributesSection):
                return False
            profiles = {
                int(attribute.value)
                for subsection in section.iter_subsections()
                if subsection.header.vendor_name == "aeabi"
                for scope in subsection.iter_subsubsections()
                for attribute in scope.iter_attributes()
                if attribute.tag == "TAG_CPU_ARCH_PROFILE"
            }
            return profiles == {ord("M")}
    except Exception:  # noqa: BLE001
        return False


def _disasm_hint(
    binary_path: Path, fmt: BinInfo, addr: int, max_bytes: int = 640
) -> str:
    """A short linear disassembly starting at ``addr`` to seed the prompt.

    Reads raw ``.text`` bytes at the function's virtual address (the binary is
    stripped, so there is no symbol/DWARF range) and linearly disassembles with
    capstone, stopping at a ``ret`` followed by padding or after ~max_bytes. This
    is a *hint*; the agent is expected to run objdump itself for the full picture.
    Returns an empty string on any failure (arch not supported, capstone absent).
    """
    try:
        from elftools.elf.elffile import ELFFile

        mclass = (
            fmt.arch == "arm" and fmt.fmt == "elf" and elf_is_arm_mclass(binary_path)
        )
        thumb = fmt.arch == "arm" and (bool(addr & 1) or mclass)
        entry = addr & ~1 if thumb else addr
        with open(binary_path, "rb") as f:
            elf = ELFFile(f)
            text = elf.get_section_by_name(".text")
            if text is None:
                return ""
            sh_addr = text["sh_addr"]
            data = text.data()
        off = entry - sh_addr
        if off < 0 or off >= len(data):
            return ""
        blob = data[off : off + max_bytes]
    except Exception:  # noqa: BLE001
        return ""

    try:
        import capstone

        am = capstone_arch_mode(fmt, thumb=thumb, mclass=mclass)
        if am is None:
            return ""
        md = capstone.Cs(*am)
        lines: list[str] = []
        for insn in md.disasm(blob, entry):
            lines.append(
                f"  0x{insn.address:x}: {insn.mnemonic} {insn.op_str}".rstrip()
            )
            if insn.mnemonic in ("ret", "retq", "bx", "pop") and len(lines) > 3:
                break
            if len(lines) >= 80:
                break
        return "\n".join(lines)
    except Exception:  # noqa: BLE001
        return ""


def render_prompt(template: str, binary: Path, function: str, address: int) -> str:
    fmt = detect(binary)
    arch = fmt.arch if fmt else "unknown"
    hint = _disasm_hint(binary, fmt, address) if fmt and fmt.fmt == "elf" else ""
    hint_block = ""
    if hint:
        hint_block = (
            "\nDISASSEMBLY HINT (linear from the entry; run objdump yourself "
            "for the authoritative full listing):\n" + hint + "\n"
        )
    return (
        template.replace("{function}", function)
        .replace("{address}", hex(address))
        .replace("{arch}", arch)
        .replace("{hint_block}", hint_block)
    )
