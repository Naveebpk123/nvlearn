#!/usr/bin/env python3
"""Zero-dependency installer for the self-hosted offline Draw.io static bundle."""

import argparse
from pathlib import Path
import shutil
import tempfile
import urllib.request
import zipfile

DEFAULT_DRAWIO_URL = "https://github.com/jgraph/drawio/archive/refs/heads/dev.zip"
TARGET_MARKER = ("src", "main", "webapp")
SKIP_TOP_DIRS = {"WEB-INF", "META-INF"}


def install_drawio(url: str = DEFAULT_DRAWIO_URL, force: bool = False) -> None:
    """Download Draw.io archive and extract the static webapp into static/vendor/drawio/."""
    repo_root = Path(__file__).resolve().parent.parent
    target_dir = repo_root / "static" / "vendor" / "drawio"

    if target_dir.exists():
        if not force:
            index_file = target_dir / "index.html"
            app_js = target_dir / "js" / "app.min.js"
            if index_file.exists() and app_js.exists():
                print(f"Draw.io is already installed at {target_dir}. Use --force to overwrite.")
                return
        shutil.rmtree(target_dir)

    target_dir.mkdir(parents=True, exist_ok=True)
    target_resolved = target_dir.resolve()

    with tempfile.TemporaryDirectory() as tmpdir:
        zip_path = Path(tmpdir) / "drawio.zip"
        print(f"Downloading Draw.io from {url}...")
        req = urllib.request.Request(url, headers={"User-Agent": "NVLearn-Drawio-Installer/1.0"})
        with urllib.request.urlopen(req, timeout=120) as resp, open(zip_path, "wb") as out:
            shutil.copyfileobj(resp, out)

        print("Extracting static webapp files...")
        extracted_count = 0
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                parts = Path(info.filename).parts
                webapp_rel = None
                for idx in range(len(parts) - len(TARGET_MARKER) + 1):
                    if parts[idx : idx + len(TARGET_MARKER)] == TARGET_MARKER:
                        webapp_rel = parts[idx + len(TARGET_MARKER) :]
                        break
                if not webapp_rel:
                    continue
                if webapp_rel[0] in SKIP_TOP_DIRS:
                    continue

                dest_path = (target_dir.joinpath(*webapp_rel)).resolve()
                if target_resolved not in dest_path.parents and dest_path != target_resolved:
                    raise RuntimeError(f"Unsafe zip entry path detected: {info.filename}")

                dest_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(dest_path, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted_count += 1

    index_file = target_dir / "index.html"
    app_js = target_dir / "js" / "app.min.js"
    if not index_file.exists() or not app_js.exists():
        raise RuntimeError(
            f"Draw.io installation incomplete: expected {index_file} and {app_js} to exist."
        )

    install_nvlearn_plugin(repo_root, target_dir)
    print(f"Successfully installed {extracted_count} Draw.io files into {target_dir}.")


_POST_CONFIG_PLUGIN_SNIPPET = """
// NVLearn Vector Eraser plugin loader (loads plugins/nvlearn-eraser.js even in offline=1 mode)
urlParams['plugins'] = '1';
(function() {
\tif (typeof App !== 'undefined') {
\t\tif (typeof App.initPluginCallback === 'function' && !App.DrawPlugins) {
\t\t\tApp.initPluginCallback();
\t\t}
\t\tif (App.prototype && !App.prototype.__nvlearnWrapped) {
\t\t\tvar origInit = App.prototype.init;
\t\t\tApp.prototype.init = function() {
\t\t\t\twindow.__nvlearnUi = this;
\t\t\t\treturn origInit.apply(this, arguments);
\t\t\t};
\t\t\tApp.prototype.__nvlearnWrapped = true;
\t\t}
\t\tif (typeof App.embedModePluginsCount === 'number') {
\t\t\tApp.embedModePluginsCount++;
\t\t}
\t}
\tif (typeof mxscript === 'function') {
\t\tmxscript('plugins/nvlearn-eraser.js');
\t} else {
\t\tvar s = document.createElement('script');
\t\ts.src = 'plugins/nvlearn-eraser.js';
\t\tdocument.head.appendChild(s);
\t}
})();
"""


def install_nvlearn_plugin(repo_root: Path, target_dir: Path) -> None:
    """Copy nvlearn-eraser.js into Draw.io plugins/ and register it in js/PostConfig.js."""
    src_plugin = repo_root / "static" / "js" / "nvlearn-eraser.js"
    if src_plugin.is_file():
        dst_plugin = target_dir / "plugins" / "nvlearn-eraser.js"
        dst_plugin.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_plugin, dst_plugin)

    post_config = target_dir / "js" / "PostConfig.js"
    if post_config.is_file():
        existing = post_config.read_text(encoding="utf-8")
        if "nvlearn-eraser.js" not in existing:
            post_config.write_text(
                existing.rstrip() + "\n" + _POST_CONFIG_PLUGIN_SNIPPET.lstrip("\n"),
                encoding="utf-8",
            )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Install self-hosted Draw.io static files for offline NVLearn diagramming."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing static/vendor/drawio/ directory.",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_DRAWIO_URL,
        help="Draw.io GitHub archive URL to download.",
    )
    args = parser.parse_args()
    install_drawio(url=args.url, force=args.force)


if __name__ == "__main__":
    main()
