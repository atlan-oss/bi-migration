"""A Power BI report without its formulas, and the model that has them, put together as a project folder, which the reader knows.

A report with a live connection holds the pages and tiles. The formulas are in the model it connects to: a model.bim, or one .tmdl file for each table,
as Power BI's own TMDL view shows them."""
import json
import shutil
import zipfile
from pathlib import Path

from board import Problem

MOST_BYTES = 200_000_000


def together(report, model, folder):
    """The folder for the reader. Nothing in the report or in the model is changed."""
    report, model = Path(report), Path(model)
    name = report.name[:-len(".Report")] if report.name.endswith(".Report") else report.stem
    pages, formulas = folder / f"{name}.Report", folder / f"{name}.SemanticModel"
    pages.mkdir(parents=True)
    (formulas / "definition").mkdir(parents=True)
    if report.is_dir():
        shutil.copytree(report, pages, dirs_exist_ok=True)
    else:
        unpack(report, pages)
    if not (pages / "definition").is_dir() and not (pages / "report.json").is_file():
        raise Problem(f"{report.name} holds no pages. Give me the report's own file as well as its model.")
    copy_model(model, formulas)
    (pages / "definition.pbir").write_text(json.dumps({"version": "4.0", "datasetReference": {"byPath": {"path": f"../{formulas.name}"}}}), encoding="utf-8")
    (formulas / "definition.pbism").write_text(json.dumps({"version": "4.2"}), encoding="utf-8")
    return folder


def unpack(report, pages):
    try:
        archive = zipfile.ZipFile(report)
    except (OSError, zipfile.BadZipFile):
        raise Problem(f"{report.name} can't be opened. Download it once more.") from None
    with archive:
        inside = [each for each in archive.infolist() if not each.is_dir()]
        parts = [each for each in inside if each.filename.startswith("Report/definition/")]
        if sum(each.file_size for each in parts) > MOST_BYTES:
            raise Problem(f"{report.name} is too large to read.")
        for each in parts:
            target = (pages / each.filename[len("Report/"):]).resolve()
            if not target.is_relative_to(pages.resolve()):
                raise Problem(f"{report.name} names a file outside its own folder, so it isn't read.")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(each))
        layout = next((each for each in inside if each.filename == "Report/Layout" and each.file_size <= MOST_BYTES), None)
        if layout and not parts:
            raw = archive.read(layout)
            how = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-16-le" if raw[1:2] == b"\0" else "utf-8-sig"
            (pages / "report.json").write_text(raw.decode(how), encoding="utf-8")


def copy_model(model, formulas):
    whole = model if model.suffix.lower() == ".bim" else next(iter(sorted(model.rglob("model.bim"))), None) if model.is_dir() else None
    tables = [model] if model.suffix.lower() == ".tmdl" else sorted(model.rglob("*.tmdl")) if model.is_dir() else []
    if whole and whole.is_file():
        shutil.copyfile(whole, formulas / "model.bim")
        shutil.rmtree(formulas / "definition")
    elif tables:
        root = model if model.is_dir() else model.parent
        for each in tables:
            target = formulas / "definition" / each.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(each, target)
    else:
        raise Problem(f"There are no formulas in {model}: no model.bim and no .tmdl file.")
