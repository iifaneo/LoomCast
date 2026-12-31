"""Import desktop exports through Krita's own batch reader in a temporary profile.

Run with PYTHONPATH set to the *reference* source. Both generations are opened
by the installed host, including its SVG importer, and compared after refresh.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def __main__(*args):
    # Called by kritarunner, which supplies its own interpreter and bindings.
    from krita import Krita

    app = Krita.instance()
    app.setBatchmode(True)
    folder = Path(os.environ["LOOMCAST_IMPORT_SAMPLES"])
    results = {"version": app.version(), "files": []}
    for sample in ("baseline", "current"):
        for path in sorted((folder / sample / "projections").rglob("*")):
            if path.suffix not in (".psd", ".png", ".svg"):
                continue
            relative = path.relative_to(folder / sample / "projections").as_posix()
            doc = app.openDocument(str(path))
            if not doc:
                raise ValueError("Failed to open " + relative)
            try:
                doc.setBatchmode(True)
                doc.waitForDone()
                nodes = doc.rootNode().childNodes()

                def pixels():
                    doc.refreshProjection()
                    doc.waitForDone()
                    data = bytes(doc.pixelData(0, 0, doc.width(), doc.height()))
                    alpha = data[3::4]
                    return dict(sha256=hashlib.sha256(data).hexdigest(),
                                minimum=min(alpha), maximum=max(alpha), ink=len(alpha)-alpha.count(0))

                entry = dict(file=relative, sample=sample, size=[doc.width(), doc.height()], image=pixels(),
                             layers=[dict(name=n.name() if path.suffix == ".psd" else None,
                                          visible=n.visible(), opacity=n.opacity(), kind=n.type(),
                                          shapes=len(n.shapes()) if n.type() == "vectorlayer" else None)
                                     for n in nodes])
                if path.suffix == ".psd" and any(not layer["visible"] for layer in entry["layers"]):
                    for node in nodes:
                        node.setVisible(True)
                    entry["revealed"] = pixels()
                results["files"].append(entry)
            finally:
                doc.setModified(False)
                doc.close()
    (folder / "result.json").write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
    return 0


def generate(exe, folder):
    from loomcast.stage.ipc import StageIPCClient
    from loomcast.stage.state import StageManager
    from loomcast.workspace import Workspace
    from portable_ipc import find_window, post, wait_for

    old, new = Workspace(folder / "baseline"), Workspace(folder / "current")
    old.root.mkdir()
    new.root.mkdir()
    mgr = StageManager()
    api = StageIPCClient(new, timeout=30)
    process = subprocess.Popen([str(exe), "--workspace", str(new.root), "--offscreen-stage"])
    try:
        hwnd = wait_for(lambda: find_window(process.pid))
        wait_for(api.is_alive)
        mgr.set_state(old, background_mode="gray", source="ui", update_anchor=False)
        for name in ("transparent", "paper", "hidden", "empty"):
            formats = ["psd", "png", "svg_layered", "svg_split"] if name == "transparent" else ["psd", "png"]
            if name in ("hidden", "empty"):
                hide = ["Planes"] if name == "hidden" else ["Perspective", "Structure", "Planes"]
                delta = {"hide_layers": hide, "layer_opacity": {"Structure": .57}}
                mgr.adjust(old, delta)
                api.stage_adjust(delta)
            options = dict(out_name=name, formats=formats, transparent=name != "paper")
            mgr.export_current(old, **options)
            api.stage_export(**options)
        post(hwnd, 0x10)
        assert process.wait(timeout=12) == 0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def verify(report):
    def files(sample):
        return {f["file"]: {k: v for k, v in f.items() if k != "sample"}
                for f in report["files"] if f["sample"] == sample}

    old = files("baseline")
    new = files("current")
    assert old.keys() == new.keys() and len(new) == 12, sorted(new)
    for path, item in new.items():
        assert old[path] == item, (path, old[path], item)
        assert item["size"] == [960, 1200], item
        assert item["image"]["ink"] or path.startswith("empty/"), item
        if path.endswith(".svg"):
            assert all(layer["kind"] == "vectorlayer" and layer["shapes"] for layer in item["layers"]), item
        elif path.endswith(".psd"):
            labels = ["Perspective", "Structure", "Planes"]
            if path.startswith("paper/"):
                labels.insert(0, "Paper")
            assert [x["name"] for x in item["layers"]] == labels, item
        if path.startswith("paper/"):
            assert item["image"]["minimum"] == 255, item
        if path.startswith("empty/"):
            assert item["image"]["maximum"] == 0, item
        if "revealed" in item:
            assert item["revealed"]["ink"] > item["image"]["ink"], item
    assert "revealed" in new["hidden/guides.psd"] and "revealed" in new["empty/guides.psd"]
    return {"host": report["version"], "matches": len(new), "checks": list(new.values())}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("runner", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="lc-import-", dir=args.out.parent) as tmp:
        folder = Path(tmp).resolve()
        generate(args.exe.resolve(strict=True), folder)
        shutil.copyfile(__file__, folder / "loomcast_import_check.py")
        env = dict(os.environ, LOOMCAST_IMPORT_SAMPLES=str(folder), PYTHONPATH=str(folder),
                   PYTHONNOUSERSITE="1", QT_QPA_PLATFORM="windows")
        for key in ("APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
            (folder / key).mkdir()
            env[key] = str(folder / key)
        proc = subprocess.run([str(args.runner.resolve(strict=True)), "-s", "loomcast_import_check"],
                              creationflags=subprocess.CREATE_NO_WINDOW, env=env, cwd=folder,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=160)
        path = folder / "result.json"
        if proc.returncode or not path.is_file():
            raise RuntimeError(proc.stdout.decode("utf-8", "replace")[-1600:])
        report = verify(json.loads(path.read_bytes()))
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print("Krita", report["host"], report["matches"], "imports identical")


if __name__ == "__main__":
    main()
