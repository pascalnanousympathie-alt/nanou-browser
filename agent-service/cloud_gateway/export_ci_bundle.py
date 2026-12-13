"""Export a bounded, public-source build bundle; never export configuration/secrets."""
from pathlib import Path
import hashlib
import json
import re
import shutil
import sys

root=Path(".cloudflare/output/v1").resolve()
dest=Path(sys.argv[1]).resolve()
commit=sys.argv[2]
if dest.exists() or not re.fullmatch(r"[0-9a-f]{40}",commit):
    raise SystemExit("Unexpected destination or commit")
config=json.loads((root/"config.json").read_text())
print("Generated config keys:", sorted(config))
modules=[]
for path in root.rglob("*"):
    if path.is_file() and path.suffix in (".js",".mjs"):
        if path.is_symlink():
            raise SystemExit("Unexpected symlink")
        rel=path.relative_to(root)
        if any(part.startswith(".") or not re.fullmatch(r"[A-Za-z0-9_.-]+",part) for part in rel.parts):
            raise SystemExit("Unexpected module path")
        modules.append((path,rel))
if not modules or len(modules)>16 or sum(p.stat().st_size for p,_ in modules)>1024*1024:
    raise SystemExit("Unexpected bundle size")
dest.mkdir(mode=0o700)
manifest={"commit":commit,"modules":[]}
for path,rel in sorted(modules,key=lambda item:str(item[1])):
    output=dest/rel
    output.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(path,output)
    manifest["modules"].append({"name":rel.as_posix(),"bytes":output.stat().st_size,
                                "sha256":hashlib.sha256(output.read_bytes()).hexdigest()})
(dest/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
print(json.dumps(manifest,indent=2))
