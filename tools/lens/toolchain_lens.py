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


def read_sigs(path: Path) -> dict[str, tuple[str, str, str, str, str]]:
    out: dict[str, tuple[str, str, str, str, str]] = {}
    for ln in path.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        parts = ln.split("\t")
        if len(parts) >= 4:
            vis = parts[4] if len(parts) >= 5 else ("internal" if parts[0].startswith("_") else "public")
            val_sig = parts[5] if len(parts) >= 6 else ""
            out[parts[0]] = (parts[1], parts[2], parts[3], vis, val_sig)
    return out


def diff_sigs(
    src: dict[str, tuple[str, str, str, str, str]],
    dst: dict[str, tuple[str, str, str, str, str]],
    src_tc: str = "",
    dst_tc: str = "",
) -> dict:
    exact_all, exact_pub = 0, 0
    shared_all, shared_pub = 0, 0
    shifted: list[str] = []
    shifted_pub: list[str] = []
    backfill: list[str] = []
    for name, (k, u, sig, vis, val_sig) in sorted(src.items()):
        if name not in dst:
            backfill.append(name)
            continue
        shared_all += 1
        if vis == "public":
            shared_pub += 1
        k2, u2, sig2, _, val_sig2 = dst[name]
        if (k, u, sig, val_sig) == (k2, u2, sig2, val_sig2):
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
    parent_of: dict[int, int] = {}
    name_line: dict[int, int] = {}
    parsed: dict[int, dict] = {}
    expr_refs_names: dict[int, list[int]] = {}
    expr_refs_exprs: dict[int, list[int]] = {}
    expr_order: list[int] = []
    decls: list[tuple[str, int, int, int]] = []
    non_reloc_nids: set[int] = set()
    non_reloc_type_eids: list[int] = []

    def is_protected(full: str) -> bool:
        return any(full == p or full.startswith(p + ".") for p in protected_prefixes)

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
                parent_of[idx] = pre
            elif "num" in o:
                pre = int(o["num"]["pre"])
                k = int(o["num"]["i"])
                names[idx] = str(k) if pre == 0 else f"{names[pre]}.{k}"
                parent_of[idx] = pre
            name_line[idx] = li
            parsed[li] = o
        elif "ie" in o:
            eid = int(o["ie"])
            expr_order.append(eid)
            if "const" in o:
                expr_refs_names[eid] = [int(o["const"]["name"])]
            elif "app" in o:
                expr_refs_exprs[eid] = [int(o["app"]["fn"]), int(o["app"]["arg"])]
            elif "lam" in o:
                expr_refs_exprs[eid] = [int(o["lam"]["type"]), int(o["lam"]["body"])]
            elif "forallE" in o:
                expr_refs_exprs[eid] = [int(o["forallE"]["type"]), int(o["forallE"]["body"])]
            elif "letE" in o:
                expr_refs_exprs[eid] = [int(o["letE"]["type"]), int(o["letE"]["value"]), int(o["letE"]["body"])]
            elif "proj" in o:
                expr_refs_names[eid] = [int(o["proj"]["typeName"])]
                expr_refs_exprs[eid] = [int(o["proj"]["struct"])]
            elif "mdata" in o:
                expr_refs_exprs[eid] = [int(o["mdata"]["expr"])]
        else:
            for kind in ("thm", "def", "opaque"):
                if kind in o:
                    d = o[kind]
                    nid = int(d["name"])
                    tid = int(d.get("type", -1))
                    vid = int(d.get("value", -1))
                    decls.append((kind, nid, tid, vid))
                    if is_protected(names.get(nid, "")) and tid >= 0:
                        non_reloc_type_eids.append(tid)
                    break
            else:
                for nk in ("axiom", "inductive", "quot"):
                    if nk in o:
                        if nk == "inductive":
                            for t in o[nk].get("types", []):
                                non_reloc_nids.add(int(t["name"]))
                                if "type" in t:
                                    non_reloc_type_eids.append(int(t["type"]))
                                for c in t.get("ctors", []):
                                    non_reloc_nids.add(int(c["name"]) if isinstance(c, dict) else int(c))
                            for c in o[nk].get("ctors", []):
                                non_reloc_nids.add(int(c["name"]) if isinstance(c, dict) else int(c))
                                if isinstance(c, dict) and "type" in c:
                                    non_reloc_type_eids.append(int(c["type"]))
                            for r in o[nk].get("recs", []):
                                non_reloc_nids.add(int(r["name"]) if isinstance(r, dict) else int(r))
                                if isinstance(r, dict) and "type" in r:
                                    non_reloc_type_eids.append(int(r["type"]))
                        elif "name" in o[nk]:
                            non_reloc_nids.add(int(o[nk]["name"]))
                            if "type" in o[nk]:
                                non_reloc_type_eids.append(int(o[nk]["type"]))

    seen_eids: set[int] = set()
    stack = list(non_reloc_type_eids)
    while stack:
        eid = stack.pop()
        if eid in seen_eids or eid < 0:
            continue
        seen_eids.add(eid)
        for n in expr_refs_names.get(eid, ()):
            non_reloc_nids.add(n)
        for sub in expr_refs_exprs.get(eid, ()):
            if sub not in seen_eids:
                stack.append(sub)

    blocked_prefixes: set[int] = set()
    children_of: dict[int, list[int]] = {}
    for nid, pre in parent_of.items():
        children_of.setdefault(pre, []).append(nid)
    for nid, full in names.items():
        if nid in non_reloc_nids or (full and is_protected(full)):
            cur = nid
            while cur:
                blocked_prefixes.add(cur)
                cur = parent_of.get(cur, 0)

    def expand_descendants(roots: set[int]) -> set[int]:
        eff = set(roots)
        st = list(roots)
        while st:
            cur = st.pop()
            for ch in children_of.get(cur, ()):
                if ch not in eff:
                    eff.add(ch)
                    st.append(ch)
        return eff

    reloc_nids: set[int] = set()
    for _, nid, _, _ in decls:
        full = names.get(nid, "")
        if full and full in shifted_names and nid in name_line and nid not in blocked_prefixes and not is_protected(full):
            reloc_nids.add(nid)

    changed = True
    while changed:
        changed = False
        effective_renamed = expand_descendants(reloc_nids)
        dirty_expr: set[int] = set()
        for eid in expr_order:
            nrefs = expr_refs_names.get(eid)
            if nrefs and any(n in effective_renamed for n in nrefs):
                dirty_expr.add(eid)
                continue
            erefs = expr_refs_exprs.get(eid)
            if erefs and any(e in dirty_expr for e in erefs):
                dirty_expr.add(eid)
        for kind, nid, tid, vid in decls:
            if nid in effective_renamed or nid not in name_line or nid in blocked_prefixes:
                continue
            full = names.get(nid, "")
            if not full or is_protected(full):
                continue
            if tid in dirty_expr or (kind == "def" and vid in dirty_expr):
                reloc_nids.add(nid)
                changed = True

    minimal_roots: list[int] = []
    for idx in sorted(reloc_nids):
        cur = parent_of.get(idx, 0)
        has_reloc_anc = False
        while cur:
            if cur in reloc_nids:
                has_reloc_anc = True
                break
            cur = parent_of.get(cur, 0)
        if not has_reloc_anc:
            minimal_roots.append(idx)

    out = list(lines)
    relocated: list[str] = []
    for idx in minimal_roots:
        full = names.get(idx, "")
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
