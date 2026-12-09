"""Build the API reference and static shop preview for GitHub Pages."""

import argparse
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns


def build(output: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    web = root / "shop" / "web"
    demo = output / "demo"
    assets = demo / "assets"

    copytree(root / "docs" / "api", output, dirs_exist_ok=True)
    copytree(web, assets, ignore=ignore_patterns("*.html"), dirs_exist_ok=True)
    copy2(root / "shop" / "catalog.json", demo)

    for source, destination in (("landing.html", "index.html"), ("index.html", "toko.html")):
        page = (web / source).read_text(encoding="utf-8")
        page = page.replace('"/assets/', '"./assets/').replace('href="/"', 'href="./"')
        page = page.replace('href="/toko"', 'href="./toko.html"')
        if source == "landing.html":
            page = page.replace("Open the shop", "Preview the shop").replace("Order now", "Preview the shop")
        else:
            page = page.replace("<body>", "<body data-preview>", 1)
            notice = (
                '<p class="preview-note">Interface preview. Try the price estimate. '
                'Accounts, keys, and payments require the local client. '
                '<a href="../">Read the API reference</a>.</p>'
            )
            page = page.replace('<div class="shop-grid">', f'{notice}\n\n    <div class="shop-grid">', 1)
        (demo / destination).write_text(page, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)
