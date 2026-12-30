"""Build a reproducible, dependency-free Python application archive."""
from pathlib import Path
import zipfile
root=Path(__file__).resolve().parents[1]
out=root/"dist"/"splitchronicle-1.0.0.pyz"
out.parent.mkdir(exist_ok=True)
files={"__main__.py":b"from splitchronicle import main\nraise SystemExit(main())\n",
       "LICENSE":(root/"LICENSE").read_bytes()}
for path in sorted((root/"splitchronicle").glob("*.py")):
    files[path.relative_to(root).as_posix()]=path.read_bytes()
with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    for name,data in sorted(files.items()):
        info=zipfile.ZipInfo(name,date_time=(2026,1,1,0,0,0))
        info.compress_type=zipfile.ZIP_DEFLATED
        info.external_attr=0o644 << 16
        z.writestr(info,data)
print(out)
