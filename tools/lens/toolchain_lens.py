#!/usr/bin/env python3
"""toolchain_lens.py - Cross-toolchain Init lenses for forward promotion (4.34 -> 4.37.1) and stepped back-projection (4.37.1 -> 4.36.0 -> 4.35.0).

  toolchain_lens.py diff --from-sigs SRC.tsv --to-sigs DST.tsv --out LENS.json
  toolchain_lens.py compose LENS1.json LENS2.json --out COMPOSED.json
  toolchain_lens.py adapt EXPORT.ndjson --lens LENS.json --out ADAPTED.ndjson [--prefix _bf]

Relocates shifted `Init` `thm`/`def`/`opaque` declarations (including internal `_private.Init.*._proof_N` subproofs)
in format-3 `lean4export` NDJSON streams so `tengai-replay` verifies their kernel proofs via `addDecl` on the target
toolchain without colliding with the target toolchain's differently-typed `Init` constants. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def read_sigs(path: Path) -> dict[str, tuple[str, str, str, str]]:
    out: dict[str, tuple[str, str, str, str]] = {}
    for ln in path.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        parts = ln.split("\t")
        if len(parts) >= 4:
            vis = parts[4] if len(parts) >= 5 else ("internal" if parts[0].startswith("_") else "public")
            out[parts[0]] = (parts[1], parts[2], parts[3], vis)
    return out


def diff_sigs(
    src: dict[str, tuple[str, str, str, str]],
    dst: dict[str, tuple[str, str, str, str]],
    src_tc: str = "",
    dst_tc: str = "",
) -> dict:
    exact_all, exact_pub = 0, 0
    shared_all, shared_pub = 0, 0
    shifted: list[str] = []
    shifted_pub: list[str] = []
    backfill: list[str] = []
    for name, (k, u, sig, vis) in sorted(src.items()):
        if name not in dst:
            backfill.append(name)
            continue
        shared_all += 1
        if vis == "public":
            shared_pub += 1
        k2, u2, sig2, _ = dst[name]
        if (k, u, sig) == (k2, u2, sig2):
            exact_all += 1
            if vis == "public":
                exact_pub += 1
        else:
            shifted.append(name)
            if vis == "public":
                shifted_pub.append(name)
    return {
        "from_toolchain": src_tc,
        "to_toolchain": dst_tc,
        "source_total": len(src),
        "target_total": len(dst),
        "shared_total": shared_all,
        "shared_public": shared_pub,
        "exact_total": exact_all,
        "exact_public": exact_pub,
        "exact_public_pct": round(100.0 * exact_pub / max(1, shared_pub), 2),
        "backfill_count": len(backfill),
        "shifted_count": len(shifted),
        "shifted_public_count": len(shifted_pub),
        "shifted": shifted,
    }


def compose_toolchain_lenses(first: dict, second: dict) -> dict:
    """Compose `T1 -> T2` with `T2 -> T3`: any Init constant shifted across either step is relocated when projecting `T1 -> T3`."""
    if first.get("to_toolchain") and second.get("from_toolchain") and first["to_toolchain"] != second["from_toolchain"]:
        raise ValueError(f"cannot compose {first['to_toolchain']} with {second['from_toolchain']}")
    combined = sorted(set(first.get("shifted", [])) | set(second.get("shifted", [])))
    return {
        "from_toolchain": first.get("from_toolchain", ""),
        "to_toolchain": second.get("to_toolchain", ""),
        "shifted_count": len(combined),
        "shifted": combined,
    }


def adapt_ndjson(
    lines: list[str],
    shifted_names: set[str],
    prefix: str = "_bf",
    protected_prefixes: tuple[str, ...] = ("Tengai",),
) -> tuple[list[str], list[str]]:
    if not shifted_names:
        return list(lines), []
    names: dict[int, str] = {0: ""}
    name_line: dict[int, int] = {}
    parsed: dict[int, dict] = {}
    decl_name_idxs: set[int] = set()

    for li, ln in enumerate(lines):
        if not ln.strip():
            continue
        o = json.loads(ln)
        if "in" in o:
            idx = int(o["in"])
            if "str" in o:
                pre = int(o["str"]["pre"])
                s = str(o["str"]["str"])
                names[idx] = s if pre == 0 else f"{names[pre]}.{s}"
            elif "num" in o:
                pre = int(o["num"]["pre"])
                k = int(o["num"]["i"])
                names[idx] = str(k) if pre == 0 else f"{names[pre]}.{k}"
            name_line[idx] = li
            parsed[li] = o
        else:
            for kind in ("thm", "def", "opaque"):
                if kind in o:
                    decl_name_idxs.add(int(o[kind]["name"]))

    out = list(lines)
    relocated: list[str] = []
    for idx in sorted(decl_name_idxs):
        full = names.get(idx, "")
        if not full or full not in shifted_names or idx not in name_line:
            continue
        if any(full == p or full.startswith(p + ".") for p in protected_prefixes):
            continue
        li = name_line[idx]
        o = parsed[li]
        if "str" in o:
            o["str"]["str"] = f"{prefix}_{o['str']['str']}"
        elif "num" in o:
            pre = o["num"]["pre"]
            k = o["num"]["i"]
            del o["num"]
            o["str"] = {"pre": pre, "str": f"{prefix}_{k}"}
        out[li] = json.dumps(o, separators=(",", ":"))
        relocated.append(full)
    return out, relocated


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    df = sub.add_parser("diff")
    df.add_argument("--from-sigs", type=Path, required=True)
    df.add_argument("--to-sigs", type=Path, required=True)
    df.add_argument("--from-tc", default="")
    df.add_argument("--to-tc", default="")
    df.add_argument("--out", type=Path, required=True)

    cp = sub.add_parser("compose")
    cp.add_argument("first", type=Path)
    cp.add_argument("second", type=Path)
    cp.add_argument("--out", type=Path, required=True)

    ad = sub.add_parser("adapt")
    ad.add_argument("export", type=Path)
    ad.add_argument("--lens", type=Path, required=True)
    ad.add_argument("--out", type=Path, required=True)
    ad.add_argument("--prefix", default="_bf")

    a = ap.parse_args(argv)
    if a.cmd == "diff":
        lens = diff_sigs(read_sigs(a.from_sigs), read_sigs(a.to_sigs), a.from_tc, a.to_tc)
        a.out.write_text(json.dumps(lens, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({k: v for k, v in lens.items() if k != "shifted"}, sort_keys=True))
        return 0
    if a.cmd == "compose":
        c = compose_toolchain_lenses(
            json.loads(a.first.read_text(encoding="utf-8")),
            json.loads(a.second.read_text(encoding="utf-8")),
        )
        a.out.write_text(json.dumps(c, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({"shifted_count": c["shifted_count"]}, sort_keys=True))
        return 0
    lens = json.loads(a.lens.read_text(encoding="utf-8"))
    adapted, relocated = adapt_ndjson(
        a.export.read_text(encoding="utf-8").splitlines(),
        set(lens.get("shifted", [])),
        prefix=a.prefix,
    )
    a.out.write_text("\n".join(adapted) + "\n", encoding="utf-8")
    print(json.dumps({"relocated": len(relocated), "sample": relocated[:10]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
