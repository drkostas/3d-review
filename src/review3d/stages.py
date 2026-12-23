"""Write a project's stages in the format the review bench reads.

A stage is one view of the model (for example the parts laid out, or the model assembled), made of
named parts. `write_stages` takes {stage name: {part name: trimesh.Trimesh}} and writes

    <out_dir>/stages.json
    <out_dir>/stages/<stage name>.glb

Each GLB holds one node per part, named after the part, with per-face colours and per-vertex
normals (from `base3d.show.display_mesh`), so the page can light it with smooth shading.

`stages.json` has one entry per stage, in the order given, plus a `meta` entry. The page lists the
stages in that order and opens the first one. A stage entry holds

- `file`, the GLB path relative to `stages.json`
- `pieces`, the number of parts
- `size_mm`, the extent of the whole stage on x, y and z
- `faces`, an optional unit vector for the direction the model faces, which sets the starting
  camera, or null
- `frames`, each part's centre and principal axes (longest first, right-handed), which the page
  uses when the reviewer turns a part about its own axes

Two names have a meaning on the page. A stage named "parts" gets an "apart" slider when `meta`
holds `offsets` ({part name: [x, y, z]}, the offset of each part from its assembled place). Parts
named "base", or "no" followed by digits (number labels), are drawn but cannot be picked, and they
get no frame.
"""
import datetime as _dt
import json
import pathlib

import numpy as np
import trimesh

from base3d import show

PART_COLOUR = (236, 236, 231, 255)


def _not_pickable(name):
    return name == "base" or (name.startswith("no") and name[2:].isdigit())


def _scene(parts, colours):
    sc = trimesh.Scene()
    for name, mesh in parts.items():
        g = show.display_mesh(mesh)
        colour = colours.get(name, PART_COLOUR)
        g.visual = trimesh.visual.ColorVisuals(g, face_colors=np.tile(colour, (len(g.faces), 1)))
        sc.add_geometry(g, geom_name=name, node_name=name)
    return sc


def _frame(mesh):
    """The part's centre, principal axes (longest first, right-handed) and spread along each."""
    # Measured on the surface, each triangle by its area. The corners alone crowd where a mesh is finely
    # detailed, and a rod with a fine collar had its long axis across it.
    tri = np.asarray(mesh.triangles, float)
    area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2.0
    if not area.sum() > 0:                       # nothing but corners to measure
        tri, area = np.repeat(np.asarray(mesh.vertices, float)[:, None], 3, axis=1), np.ones(len(mesh.vertices))
    w = area / area.sum()
    tri = tri - w @ tri.mean(axis=1)
    whole = tri.sum(axis=1)
    cov = (np.einsum("t,tij,tik->jk", w, tri, tri) + np.einsum("t,ti,tj->ij", w, whole, whole)) / 12.0
    # rounding noise is cleared, or it turns the axes of a part that is as wide as it is deep
    cov[np.abs(cov) < 1e-9 * np.trace(cov)] = 0.0
    spread, ax = np.linalg.eigh(cov)
    spread, ax = np.sqrt(np.maximum(spread[::-1], 0.0)), ax.T[::-1].copy()
    # An axis has no direction of its own, and the page says "-its long axis". Each one points to the
    # side where the part reaches further out, so it turns with the part. On a part that is the same
    # on both sides it points along the world axis it is nearest to.
    for k in range(2):
        a, b, c = (tri @ ax[k]).T
        lean = float(w @ (a**3 + b**3 + c**3 + (a + b) * (b + c) * (c + a) - a * b * c)) / 10.0
        if abs(lean) <= 1e-3 * max(spread[k], 1e-9) ** 3:
            lean = ax[k][np.argmax(np.abs(ax[k]) > np.abs(ax[k]).max() - 1e-6)]
        if lean < 0:
            ax[k] = -ax[k]
    if np.linalg.det(ax) < 0:
        ax[2] = -ax[2]
    return {
        "centre": [round(float(v), 3) for v in mesh.bounds.mean(axis=0)],
        "axes": [[round(float(v), 5) for v in a] for a in ax],
        "spread": [round(float(v), 3) for v in spread],
    }


def write_stages(stages, out_dir, faces=None, offsets=None, colours=None, meta=None,
                 labels=None, order=None, default=None, pivots=None, carries=None,
                 pivot_stage=None):
    """Write `stages` ({stage: {part: Trimesh}}) for the bench and return the stages.json dict.

    `faces` is the direction the model faces (three numbers) or None. `offsets` is
    {part name: [x, y, z]} for the "parts" stage's slider. `colours` is {part name: RGBA}, and any
    part not named there is drawn in `PART_COLOUR`. `meta` is a dict of extra keys for the `meta`
    entry.

    `pivots` is {part name: [x, y, z]}, the point the bench turns that part about instead of the
    middle of its box (a hand turns about its wrist). The points are in the coordinates of
    `pivot_stage` ("assembled" when there is one, otherwise the first stage), and each other stage
    gets them moved by however far the part's own box moved between the two stages. `carries` is
    {part name: [part names]}: the parts the bench moves and turns together with it (a cup in a
    hand), the way the build will.
    """
    for name in list(order or []) + ([default] if default else []) + list(labels or {}):
        if name not in stages:
            raise ValueError(f"{name!r} is named in labels, order or default but is not a stage")
    out_dir = pathlib.Path(out_dir)
    folder = out_dir / "stages"
    folder.mkdir(parents=True, exist_ok=True)
    colours = colours or {}
    if faces is not None:
        f = np.asarray(faces, float)
        faces = [round(float(v), 4) for v in f / max(float(np.linalg.norm(f)), 1e-9)]
    info = {}
    names = set()
    for stage, parts in stages.items():
        if stage == "meta" or not stage or "/" in stage or "\\" in stage or stage.startswith("."):
            raise ValueError(f"{stage!r} cannot be used as a stage name")
        if not parts:
            raise ValueError(f"stage {stage!r} has no parts")
        sc = _scene(parts, colours)
        (folder / f"{stage}.glb").write_bytes(trimesh.exchange.gltf.export_glb(sc))
        whole = trimesh.util.concatenate([trimesh.Trimesh(m.vertices, m.faces, process=False)
                                          for m in parts.values()])
        extent = whole.bounds[1] - whole.bounds[0]
        frames = {}
        for name, mesh in parts.items():
            names.add(name)
            if _not_pickable(name):
                continue
            try:
                frames[name] = _frame(mesh)
            except Exception:
                continue
        info[stage] = {"file": f"stages/{stage}.glb",
                       "pieces": len(parts),
                       "size_mm": [round(float(v), 1) for v in extent],
                       "faces": faces,
                       "frames": frames}
    info["meta"] = {"part_order": sorted(names),
                    "built_at": _dt.datetime.now(_dt.timezone.utc).isoformat()}
    if offsets:
        info["meta"]["offsets"] = {n: [round(float(v), 3) for v in off]
                                   for n, off in offsets.items()}
    for key, value in (("stage_labels", labels), ("stage_order", order), ("default_stage", default)):
        if value:
            info["meta"][key] = dict(value) if key == "stage_labels" else (list(value) if key == "stage_order" else value)
    if pivots:
        ref = pivot_stage or ("assembled" if "assembled" in stages else next(iter(stages)))
        if ref not in stages:
            raise ValueError(f"pivot_stage {ref!r} is not a stage")
        for stage, parts in stages.items():
            got = {}
            for name, at in pivots.items():
                if name not in parts or name not in stages[ref]:
                    continue
                shift = parts[name].bounds.mean(axis=0) - stages[ref][name].bounds.mean(axis=0)
                got[name] = [round(float(v), 3) for v in np.asarray(at, float) + shift]
            if got:
                info[stage]["pivots"] = got
    if carries:
        info["meta"]["carries"] = {n: [str(c) for c in cs] for n, cs in carries.items()}
    if meta:
        info["meta"].update(meta)
    (out_dir / "stages.json").write_text(json.dumps(info, indent=2))
    return info


def stages_from_files(paths, stage="parts"):
    """One stage built from mesh files, each part named after its file name without the suffix."""
    parts = {}
    for p in paths:
        p = pathlib.Path(p)
        mesh = trimesh.load(p, force="mesh")
        name = p.stem
        if name in parts:
            raise ValueError(f"two files give the part name {name!r}")
        parts[name] = mesh
    return {stage: parts}
