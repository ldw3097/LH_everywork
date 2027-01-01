"""Create a Windows deployment archive from explicitly allowed files."""

import hashlib
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
dist = root / "dist"
target = root / "target/x86_64-pc-windows-gnullvm/release/everywork.exe"
database = root / "data-server/everywork.db"
vendor = dist / "offline/vendor"
if not vendor.is_dir():
    raise RuntimeError("Run cargo vendor --locked --offline dist/offline/vendor first")
archive = dist / "LH-everywork-win-x64.zip"
files = {"everywork.exe": target, "data/everywork.db": database}
for f in (root / "deploy/windows").iterdir():
    if f.name in {
        "README.md",
        "preview.cmd",
        "wiki.cmd",
        "check.cmd",
        "issue-reader.ps1",
        "site.conf.example",
    }:
        files[f.name] = f
for name in ["LICENSE", "THIRD_PARTY_NOTICES"]:
    files["licenses/mermaid/" + name] = root / "design/app/vendor/mermaid-tiny" / name
for f in vendor.iterdir():
    for entry in f.iterdir():
        if (
            entry.name.upper().startswith(("LICENSE", "COPYING", "NOTICE"))
            and entry.is_file()
        ):
            files["licenses/" + f.name + "/" + entry.name] = entry
for license_file in (root / ".build-tools").glob("llvm-mingw-*/LICENSE.TXT"):
    files["licenses/llvm-mingw/LICENSE.TXT"] = license_file
with zipfile.ZipFile(
    archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
) as out:
    checks = []
    for name, source in sorted(files.items()):
        h = hashlib.sha256()
        with source.open("rb") as reader, out.open(name, "w") as writer:
            while chunk := reader.read(1024 * 1024):
                if name.endswith(".cmd"):
                    chunk = chunk.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                h.update(chunk)
                writer.write(chunk)
        checks.append(h.hexdigest() + "  " + name)
    out.writestr("SHA256SUMS.txt", "\n".join(checks) + "\n")
with zipfile.ZipFile(archive) as z:
    if z.testzip():
        raise RuntimeError("archive integrity")
print(
    archive,
    archive.stat().st_size,
    "bytes",
    hashlib.sha256(archive.read_bytes()).hexdigest(),
)
