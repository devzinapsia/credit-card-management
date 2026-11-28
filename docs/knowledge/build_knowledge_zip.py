"""Build the Knowledge ZIP of the credit card instructions.

Format: the one of the ``knowledge_transfer`` module (Zinapsia, submodule
``zinapsia/knowledge``), ``format_version`` 1. Run it after every change of
the module or of the articles:

    python3 docs/knowledge/build_knowledge_zip.py

The result goes to ``docs/<zip_name>``, ready for *Knowledge > Transfer >
Import*. The "Circuito de tarjetas de crédito" article is taken as is from
the original Knowledge export (with its images).
"""

import io
import json
import os
import zipfile
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.dirname(HERE)


def main():
    config = json.load(open(os.path.join(HERE, "articles.json"), encoding="utf-8"))
    source = zipfile.ZipFile(os.path.join(HERE, config["source_zip"]))
    manifest_articles, files = [], {}
    for sequence, article in enumerate(config["articles"], start=1):
        key = article["key"]
        if article["body"].startswith("SOURCE_ZIP:"):
            body = source.read(article["body"].split(":", 1)[1]).decode("utf-8")
        else:
            body = open(os.path.join(HERE, article["body"]), encoding="utf-8").read()
        path = f"articles/{key}/body.html"
        files[path] = body.encode("utf-8")
        manifest_articles.append({
            "key": key,
            "parent_key": article["parent"],
            "sequence": sequence * 10,
            "name": article["name"],
            "icon": article.get("icon", ""),
            "full_width": False,
            "is_article_item": False,
            "body": path,
            "cover": None,
            "stage_key": None,
            "stages": [],
            "properties_definition": [],
            "properties": {},
            "attachments": [],
        })
    manifest = {
        "format_version": 1,
        "odoo_series": "19.0",
        "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "articles": manifest_articles,
        "attachments": [],
        "warnings": [],
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        for path, content in files.items():
            archive.writestr(path, content)
    target = os.path.join(DOCS, config["zip_name"])
    with open(target, "wb") as handle:
        handle.write(buffer.getvalue())
    print(f"{target}: {len(manifest_articles)} articles, {len(buffer.getvalue()) // 1024} KB")


if __name__ == "__main__":
    main()
