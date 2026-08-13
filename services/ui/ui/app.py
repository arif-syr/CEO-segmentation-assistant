"""Gradio UI — the human end of the data flywheel (BUILD_PROMPT.md §4c).

Workflow it exposes, matching the spec end-to-end:
  register/select an image → click points (fg/bg) → see the polygon → refine
  (further clicks reuse the prior mask's logits) → accept with a label →
  "find similar" feeds the accepted mask back as a visual exemplar →
  accept suggestions → browse annotations and their train/val/test split →
  run a full-scene tiled job.

Talks to the API over HTTP only (ui/client.py); no DB, no model access.
Callback functions are kept small and stateless (state lives in gr.State
values) so the logic helpers can be unit-tested without launching a server.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

import gradio as gr

from .client import ApiClient, ApiError
from .overlay import draw_polygons, geometry_to_pixel_rings
from .render import render_to_rgb


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested)
# ---------------------------------------------------------------------------

def image_choice(image: dict) -> str:
    """One dropdown entry per registered image; the id stays parseable."""
    name = os.path.basename(image["source_uri"])
    crs = image.get("crs") or "pixel-space"
    return f"{name} [{crs}] :: {image['image_id']}"


def choice_to_image_id(choice: str) -> str:
    return choice.rsplit(":: ", 1)[-1].strip()


def annotation_rows(annotations: list[dict]) -> list[list[Any]]:
    return [
        [
            a["annotation_id"],
            a["label"],
            a["status"],
            a["source"],
            a["split"],
            round(a["score"], 3) if a.get("score") is not None else None,
        ]
        for a in annotations
    ]


def feature_rings(polygon_feature: dict, source_uri: str) -> list:
    properties = polygon_feature.get("properties", {})
    return geometry_to_pixel_rings(
        polygon_feature["geometry"],
        coord_space=properties.get("coord_space", "pixel"),
        source_uri=source_uri,
    )


# Extensions the API can register. JPEGs are deliberately excluded: the schema
# only knows 'geotiff' and 'png', and calling a JPEG a PNG would be a lie —
# they are reported as skipped rather than silently mislabelled.
REGISTERABLE_SUFFIXES = {".tif", ".tiff", ".gtiff", ".png"}
SKIPPABLE_SUFFIXES = {".jpg", ".jpeg", ".webp", ".bmp"}


def tiled_readiness(image: dict) -> tuple[bool, str]:
    """Can this image be swept tile-by-tile, and how do we say so plainly?

    samgeo's tiled sweep operates on geographic windows and rejects anything
    without georeferencing. Checking here means the refusal is explained before
    a job is created, instead of surfacing later as a failed job.
    """
    name = os.path.basename(image["source_uri"])
    if image["kind"] != "geotiff":
        return False, (
            f"{name} is a {image['kind'].upper()} with no georeferencing. "
            "Tiled sweeps operate on geographic windows and need a GeoTIFF — "
            "use the Segment tab for point and box prompts on this image."
        )
    return True, (
        f"{name} — GeoTIFF, {image['crs']}, "
        f"{image['width']}×{image['height']}. Ready to sweep."
    )


def images_dir() -> Path:
    """Where source images live, inside the shared /data volume."""
    return Path(os.environ.get("UI_IMAGES_DIR", "/data/images"))


def discover_unregistered(client: ApiClient, directory: Path | None = None):
    """Files sitting in the images folder that the API doesn't know about.

    Returns (to_register, skipped). Lets the image list reflect the folder
    without anyone typing container paths by hand.
    """
    directory = directory or images_dir()
    if not directory.is_dir():
        return [], []
    known = {img["source_uri"] for img in client.list_images()}
    to_register, skipped = [], []
    for path in sorted(directory.iterdir()):
        if not path.is_file() or str(path) in known:
            continue
        suffix = path.suffix.lower()
        if suffix in REGISTERABLE_SUFFIXES:
            to_register.append(path)
        elif suffix in SKIPPABLE_SUFFIXES:
            skipped.append(path)
    return to_register, skipped


def sync_images(client: ApiClient, directory: Path | None = None) -> tuple[list[dict], str]:
    """Register anything new on disk, then return the full list and a note."""
    to_register, skipped = discover_unregistered(client, directory)
    registered, failed = [], []
    for path in to_register:
        try:
            registered.append(client.register_image(str(path)))
        except ApiError as exc:
            failed.append(f"{path.name}: {exc.detail}")

    notes = []
    if registered:
        notes.append(f"registered {len(registered)} new image(s)")
    if skipped:
        notes.append(
            f"skipped {len(skipped)} unsupported file(s) "
            f"({', '.join(p.name for p in skipped[:3])}) — only GeoTIFF and PNG are supported"
        )
    if failed:
        notes.append("failed: " + "; ".join(failed))
    return client.list_images(), "; ".join(notes)


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

def create_ui(client: ApiClient) -> gr.Blocks:
    with gr.Blocks(title="SAM-3 segmentation service") as demo:
        gr.Markdown("# SAM-3 remote-sensing segmentation")

        # ---- shared state ----
        image_meta = gr.State(None)        # dict from /images
        base_rgb = gr.State(None)          # np array of the displayed image
        points_state = gr.State([])        # [{"x","y","label"}] accumulated clicks
        last_annotation = gr.State(None)   # last proposed annotation id
        accepted_annotation = gr.State(None)  # last accepted annotation id
        suggestion_ids = gr.State([])      # annotation ids from /segment/concept
        # Pixel rings of the current suggestions, kept so a later interactive
        # click can redraw them instead of wiping them off the canvas.
        suggestion_rings = gr.State([])

        with gr.Row():
            health_box = gr.Textbox(label="API status", interactive=False, scale=1)
            check_health = gr.Button("Check health", scale=0)

        def on_health() -> str:
            try:
                return client.healthz()["status"]
            except Exception as exc:  # API down entirely
                return f"unreachable: {exc}"

        check_health.click(on_health, outputs=health_box)

        with gr.Tab("Segment"):
            with gr.Row():
                with gr.Column(scale=1):
                    upload = gr.File(
                        label="Add image (GeoTIFF or PNG)",
                        file_types=[".tif", ".tiff", ".png"],
                    )
                    image_dropdown = gr.Dropdown(
                        label="Registered images", choices=[], interactive=True
                    )
                    refresh_btn = gr.Button("Rescan image folder")
                    click_mode = gr.Radio(
                        ["foreground", "background"],
                        value="foreground",
                        label="Click adds a … point",
                    )
                    refine_check = gr.Checkbox(
                        label="Refine last mask (feed its logits back)", value=True
                    )
                    clear_btn = gr.Button("Clear points / start new object")
                    label_box = gr.Textbox(label="Label", value="field")
                    accept_btn = gr.Button("Accept last mask with label", variant="primary")
                    with gr.Group():
                        gr.Markdown(
                            "**Find similar** — finds every matching instance in the "
                            "image. Give a word, tick the exemplar box to also show "
                            "SAM-3 the last mask you accepted, or do both (the word "
                            "names the concept, the exemplar shows what you mean)."
                        )
                        concept_text = gr.Textbox(label="Text, e.g. 'agricultural field'")
                        use_exemplar = gr.Checkbox(
                            label="Also use the last accepted mask as an example",
                            value=False,
                        )
                        similar_btn = gr.Button("Find similar instances")
                        accept_all_btn = gr.Button("Accept all suggestions")
                        clear_suggestions_btn = gr.Button("Clear suggestions")
                    status_box = gr.Textbox(label="Status", interactive=False, lines=2)
                with gr.Column(scale=3):
                    display = gr.Image(label="Image (click to segment)", interactive=False)

            def on_refresh():
                """Register anything new in the images folder, then list."""
                try:
                    images, note = sync_images(client)
                except ApiError as exc:
                    return gr.update(), f"could not list images: {exc.detail}"
                choices = [image_choice(i) for i in images]
                return gr.update(choices=choices), note or f"{len(choices)} image(s)"

            def on_upload(file_obj):
                """Copy an uploaded file into the shared images folder and
                register it — no container paths to type."""
                if file_obj is None:
                    return gr.update(), gr.update(), "no file selected"
                source = Path(getattr(file_obj, "name", file_obj))
                target_dir = images_dir()
                try:
                    target_dir.mkdir(parents=True, exist_ok=True)
                    target = target_dir / source.name
                    if not target.exists():
                        shutil.copyfile(source, target)
                except OSError as exc:
                    return gr.update(), gr.update(), f"could not save upload: {exc}"

                try:
                    image = client.register_image(str(target))
                except ApiError as exc:
                    return gr.update(), gr.update(), f"register failed: {exc.detail}"

                images = client.list_images()
                choices = [image_choice(i) for i in images]
                selected = next(
                    (c for c in choices if choice_to_image_id(c) == image["image_id"]),
                    None,
                )
                # auto-select the freshly uploaded image so it is ready to click
                return (
                    gr.update(choices=choices, value=selected),
                    None,
                    f"added {target.name} ({image['kind']}) — selected",
                )

            def on_select(choice: str):
                if not choice:
                    return None, None, [], None, None, [], [], "", None
                image = client.get_image(choice_to_image_id(choice))
                try:
                    rgb = render_to_rgb(image["source_uri"])
                except (FileNotFoundError, ImportError, OSError) as exc:
                    return None, None, [], None, None, [], [], f"cannot display: {exc}", None
                crs_note = image["crs"] or "no CRS — pixel coordinates only"
                message = (
                    f"loaded {image['source_uri']} "
                    f"({image['width']}×{image['height']}, {crs_note})"
                )
                return image, rgb, [], None, None, [], [], message, rgb

            def on_click(
                image: dict | None,
                rgb,
                points: list[dict],
                last_id: str | None,
                existing_rings: list,
                mode: str,
                refine: bool,
                label: str,
                evt: gr.SelectData,
            ):
                if image is None or rgb is None:
                    return gr.update(), points, last_id, "select an image first"
                x, y = float(evt.index[0]), float(evt.index[1])
                points = points + [
                    {"x": x, "y": y, "label": 1 if mode == "foreground" else 0}
                ]
                try:
                    result = client.segment_interactive(
                        image_id=image["image_id"],
                        points=points,
                        prior_annotation_id=last_id if refine else None,
                        label=label or "unlabeled",
                    )
                except ApiError as exc:
                    return gr.update(), points[:-1], last_id, f"segment failed: {exc.detail}"
                rings = feature_rings(result["polygon"], image["source_uri"])
                # Draw any outstanding "find similar" suggestions underneath the
                # new mask. Previously only the new polygon was drawn, so a single
                # click made a whole set of suggestions appear to vanish (they were
                # never deleted — just no longer painted).
                overlaid = draw_polygons(
                    rgb,
                    list(existing_rings or []) + [rings],
                    [(p["x"], p["y"], p["label"]) for p in points],
                )
                score = result["polygon"]["properties"].get("score")
                message = (
                    f"proposed {result['annotation_id']} (score {score}); "
                    "click again to correct, or accept"
                )
                if existing_rings:
                    message += f" — {len(existing_rings)} suggestion(s) still shown"
                return overlaid, points, result["annotation_id"], message

            def on_clear(rgb, existing_rings: list):
                """Start a new object, but keep any suggestions on screen."""
                canvas = (
                    draw_polygons(rgb, list(existing_rings)) if existing_rings else rgb
                )
                return canvas, [], None, "points cleared — next click starts a new object"

            def on_clear_suggestions(rgb):
                return rgb, [], [], "suggestions cleared"

            def on_accept(last_id: str | None, label: str):
                if not last_id:
                    return None, "nothing to accept — click on the image first"
                try:
                    client.update_annotation(
                        last_id, status="accepted", label=label or "unlabeled"
                    )
                except ApiError as exc:
                    return None, f"accept failed: {exc.detail}"
                return last_id, f"accepted {last_id} as {label!r} — it is now training data"

            def on_similar(
                image: dict | None,
                rgb,
                accepted_id: str | None,
                text: str,
                exemplar: bool,
            ):
                if image is None or rgb is None:
                    return gr.update(), [], [], "select an image first"
                if exemplar and not accepted_id:
                    # Be explicit rather than silently falling back to text-only,
                    # which is what made this feature so confusing.
                    if not text:
                        return gr.update(), [], [], (
                            "tick-box is on but nothing has been accepted yet — "
                            "accept a mask first, or type some text"
                        )
                    return_note = " (no accepted mask yet, so text only)"
                else:
                    return_note = ""
                exemplar_ids = [accepted_id] if (exemplar and accepted_id) else None
                if not text and not exemplar_ids:
                    return gr.update(), [], [], (
                        "type some text, or accept a mask and tick the example box"
                    )
                try:
                    result = client.segment_concept(
                        image_id=image["image_id"],
                        text=text or None,
                        exemplar_annotation_ids=exemplar_ids,
                    )
                except ApiError as exc:
                    return gr.update(), [], [], f"find similar failed: {exc.detail}"
                instances = result["instances"]
                all_rings = [
                    feature_rings(i["polygon"], image["source_uri"]) for i in instances
                ]
                overlaid = draw_polygons(rgb, all_rings)
                ids = [i["annotation_id"] for i in instances]
                how = "text + example" if (text and exemplar_ids) else (
                    "example" if exemplar_ids else "text"
                )
                return overlaid, ids, all_rings, (
                    f"{len(ids)} suggestion(s) from {how}{return_note} — "
                    "not yet accepted"
                )

            def on_accept_all(ids: list[str], label: str):
                if not ids:
                    return "no suggestions to accept"
                for annotation_id in ids:
                    client.update_annotation(annotation_id, status="accepted",
                                             label=label or "unlabeled")
                return f"accepted {len(ids)} suggestion(s) as {label!r}"

            upload.upload(on_upload, inputs=upload,
                          outputs=[image_dropdown, upload, status_box])
            refresh_btn.click(on_refresh, outputs=[image_dropdown, status_box])
            image_dropdown.change(
                on_select,
                inputs=image_dropdown,
                outputs=[image_meta, base_rgb, points_state, last_annotation,
                         accepted_annotation, suggestion_ids, suggestion_rings,
                         status_box, display],
            )
            display.select(
                on_click,
                inputs=[image_meta, base_rgb, points_state, last_annotation,
                        suggestion_rings, click_mode, refine_check, label_box],
                outputs=[display, points_state, last_annotation, status_box],
            )
            clear_btn.click(on_clear, inputs=[base_rgb, suggestion_rings],
                            outputs=[display, points_state, last_annotation, status_box])
            accept_btn.click(on_accept, inputs=[last_annotation, label_box],
                             outputs=[accepted_annotation, status_box])
            similar_btn.click(
                on_similar,
                inputs=[image_meta, base_rgb, accepted_annotation, concept_text,
                        use_exemplar],
                outputs=[display, suggestion_ids, suggestion_rings, status_box],
            )
            accept_all_btn.click(on_accept_all, inputs=[suggestion_ids, label_box],
                                 outputs=status_box)
            clear_suggestions_btn.click(
                on_clear_suggestions,
                inputs=base_rgb,
                outputs=[display, suggestion_ids, suggestion_rings, status_box],
            )

        with gr.Tab("Full scene (tiled)"):
            gr.Markdown(
                "Runs a sliding-window text-prompt sweep over the whole scene "
                "as a background job — no downsampling, no HTTP timeout.\n\n"
                "**Requires a georeferenced GeoTIFF.** Tiling works in geographic "
                "windows, so a plain PNG cannot be swept."
            )
            with gr.Row():
                tiled_image_dropdown = gr.Dropdown(
                    label="Image to sweep", choices=[], interactive=True, scale=3
                )
                tiled_refresh_btn = gr.Button("Refresh", scale=0)
            tiled_image_note = gr.Textbox(
                label="Selected image", interactive=False, lines=1
            )
            tiled_text = gr.Textbox(label="Text prompt", value="field")
            with gr.Row():
                tile_size = gr.Number(label="Tile size", value=1024, precision=0)
                overlap = gr.Number(label="Overlap", value=128, precision=0)
            tiled_btn = gr.Button("Start tiled job")
            job_id_box = gr.Textbox(label="Job id", interactive=False)
            poll_btn = gr.Button("Poll job")
            job_status_box = gr.Textbox(label="Job status", interactive=False, lines=6)

            def on_tiled_refresh():
                try:
                    images, _ = sync_images(client)
                except ApiError as exc:
                    return gr.update(), f"could not list images: {exc.detail}"
                return gr.update(choices=[image_choice(i) for i in images]), ""

            def describe_tiled_choice(choice: str) -> str:
                """Say plainly which image is selected and whether it can be swept."""
                if not choice:
                    return "no image selected"
                try:
                    image = client.get_image(choice_to_image_id(choice))
                except ApiError as exc:
                    return f"could not load image: {exc.detail}"
                return tiled_readiness(image)[1]

            def on_tiled(choice: str, text: str, tile: float, over: float):
                if not choice:
                    return "", "pick an image to sweep first"
                try:
                    image = client.get_image(choice_to_image_id(choice))
                except ApiError as exc:
                    return "", f"could not load image: {exc.detail}"
                # Refuse before creating a job, so the reason is visible up front
                # rather than as a failed job the user has to go and poll for.
                ready, note = tiled_readiness(image)
                if not ready:
                    return "", note
                try:
                    job = client.segment_tiled(
                        image["image_id"], text, int(tile), int(over)
                    )
                except ApiError as exc:
                    return "", f"tiled failed: {exc.detail}"
                return job["job_id"], f"queued — poll {job['poll']}"

            def on_poll(job_id: str):
                if not job_id:
                    return "no job started"
                try:
                    return json.dumps(client.get_job(job_id), indent=2)
                except ApiError as exc:
                    return f"poll failed: {exc.detail}"

            tiled_btn.click(
                on_tiled,
                inputs=[tiled_image_dropdown, tiled_text, tile_size, overlap],
                outputs=[job_id_box, job_status_box],
            )
            poll_btn.click(on_poll, inputs=job_id_box, outputs=job_status_box)
            tiled_refresh_btn.click(
                on_tiled_refresh, outputs=[tiled_image_dropdown, tiled_image_note]
            )
            tiled_image_dropdown.change(
                describe_tiled_choice,
                inputs=tiled_image_dropdown,
                outputs=tiled_image_note,
            )

        with gr.Tab("Annotations"):
            gr.Markdown(
                "Everything accepted here is the fine-tuning training set. "
                "Splits are normally assigned automatically at export time; "
                "set one manually only to pin an annotation to a split."
            )
            with gr.Row():
                filter_status = gr.Dropdown(
                    ["all", "proposed", "accepted", "rejected"], value="all",
                    label="Status filter",
                )
                table_refresh = gr.Button("Refresh")
            table = gr.Dataframe(
                headers=["annotation_id", "label", "status", "source", "split", "score"],
                interactive=False,
            )
            with gr.Row():
                edit_id = gr.Textbox(label="Annotation id")
                edit_split = gr.Dropdown(
                    ["train", "val", "test", "unassigned"], label="Split", value="train"
                )
                split_btn = gr.Button("Assign split")
                reject_btn = gr.Button("Reject")
            edit_status = gr.Textbox(label="Result", interactive=False)

            def on_table(image: dict | None, status: str):
                annotations = client.list_annotations(
                    image_id=image["image_id"] if image else None,
                    status=None if status == "all" else status,
                )
                return annotation_rows(annotations)

            def on_split(annotation_id: str, split: str):
                if not annotation_id:
                    return "paste an annotation id first"
                try:
                    client.update_annotation(annotation_id.strip(), split=split)
                except ApiError as exc:
                    return f"failed: {exc.detail}"
                return f"{annotation_id} → split={split}"

            def on_reject(annotation_id: str):
                if not annotation_id:
                    return "paste an annotation id first"
                try:
                    client.update_annotation(annotation_id.strip(), status="rejected")
                except ApiError as exc:
                    return f"failed: {exc.detail}"
                return f"{annotation_id} rejected"

            table_refresh.click(on_table, inputs=[image_meta, filter_status], outputs=table)
            split_btn.click(on_split, inputs=[edit_id, edit_split], outputs=edit_status)
            reject_btn.click(on_reject, inputs=edit_id, outputs=edit_status)

        # Populate both image pickers on page load, registering anything new in
        # the images folder — no manual "register path then refresh" dance.
        demo.load(on_health, outputs=health_box)
        demo.load(on_refresh, outputs=[image_dropdown, status_box])
        demo.load(on_tiled_refresh, outputs=[tiled_image_dropdown, tiled_image_note])

    return demo


def main() -> None:
    api_url = os.environ.get("UI_API_URL", "http://localhost:8000")
    demo = create_ui(ApiClient(api_url))
    demo.launch(
        server_name=os.environ.get("UI_HOST", "0.0.0.0"),
        server_port=int(os.environ.get("UI_PORT", "7860")),
    )


if __name__ == "__main__":
    main()
