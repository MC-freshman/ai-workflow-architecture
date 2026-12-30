"""1.0.3 候选修订：verify 从 recipes/windows.json 回退读取；补 imports。"""
import hashlib
import json
from pathlib import Path

enc = "utf-8"
gw = Path(r"<workspace-root>\software\_gateway\versions\1.0.3\gateway.py")
text = gw.read_text(encoding=enc)

if "import os\n" not in text.split("def ")[0]:
    text = text.replace("import subprocess", "import os\nimport subprocess", 1)
if "from pathlib import Path" not in text.split("def ")[0]:
    text = text.replace("import json", "import json\nfrom pathlib import Path", 1)

pairs = [
    ("    def live_capabilities(self, manifest, snapshot):",
     "    def live_capabilities(self, manifest, snapshot, directory):"),
    ("            live = sorted(self.live_capabilities(manifest, snapshot))",
     "            live = sorted(self.live_capabilities(manifest, snapshot, directory))"),
    ("            verify = manifest.get('verify') or {}",
     """            verify = manifest.get('verify') or {}
            if not verify:
                recipe_path = Path(str(directory)) / 'recipes' / 'windows.json'
                if recipe_path.is_file():
                    verify = json.loads(recipe_path.read_text(encoding='utf-8-sig')).get('verify') or {}"""),
]
for old, new in pairs:
    if old not in text:
        print("ANCHOR MISS:", old[:60])
        raise SystemExit(1)
    text = text.replace(old, new, 1)
gw.write_text(text, encoding=enc, newline="\n")

vdir = gw.parent
src = json.loads((vdir / "SOURCE.json").read_text(encoding=enc))
src["reason"] += "（候选内修订：verify 增加 recipes/windows.json 回退读取，未对外发布前完成）"
(vdir / "SOURCE.json").write_text(json.dumps(src, ensure_ascii=False, indent=1) + "\n",
                                  encoding=enc, newline="\n")

lines = []
for p in sorted(vdir.rglob("*")):
    if p.is_file() and p.name != "SHA256SUMS":
        lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(vdir).as_posix())
(vdir / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding=enc, newline="\n")
print("amended OK")
