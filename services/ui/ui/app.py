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
                    path_box = gr.Textbox(
                        label="Image path (as seen by the API, e.g. /data/scene.tif)"
                    )
                    register_btn = gr.Button("Register image")
                    image_dropdown = gr.Dropdown(
                        label="Registered images", choices=[], interactive=True
                    )
                    refresh_btn = gr.Button("Refresh list")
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
                            "**Find similar** — uses the last *accepted* mask as a "
                            "visual exemplar (text optional)"
                        )
                        concept_text = gr.Textbox(label="Optional text, e.g. 'agricultural field'")
                        use_exemplar = gr.Checkbox(label="Use accepted mask as exemplar", value=True)
                        similar_btn = gr.Button("Find similar instances")
                        accept_all_btn = gr.Button("Accept all suggestions")
                    status_box = gr.Textbox(label="Status", interactive=False, lines=2)
                with gr.Column(scale=3):
                    display = gr.Image(label="Image (click to segment)", interactive=False)

            def on_refresh():
                images = client.list_images()
                return gr.update(choices=[image_choice(i) for i in images])

            def on_register(path: str):
                try:
                    image = client.register_image(path.strip())
                except ApiError as exc:
                    return gr.update(), f"register failed: {exc.detail}"
                return on_refresh(), f"registered {image['image_id']} ({image['kind']})"

            def on_select(choice: str):
                if not choice:
                    return None, None, [], None, None, "", None
                image = client.get_image(choice_to_image_id(choice))
                try:
                    rgb = render_to_rgb(image["source_uri"])
                except FileNotFoundError as exc:
                    return None, None, [], None, None, str(exc), None
                crs_note = image["crs"] or "no CRS — pixel coordinates only"
                message = (
                    f"loaded {image['source_uri']} "
                    f"({image['width']}×{image['height']}, {crs_note})"
                )
                return image, rgb, [], None, None, message, rgb

            def on_click(
                image: dict | None,
                rgb,
                points: list[dict],
                last_id: str | None,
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
                overlaid = draw_polygons(
                    rgb, [rings], [(p["x"], p["y"], p["label"]) for p in points]
                )
                score = result["polygon"]["properties"].get("score")
                message = (
                    f"proposed {result['annotation_id']} (score {score}); "
                    "click again to correct, or accept"
                )
                return overlaid, points, result["annotation_id"], message

            def on_clear(rgb):
                return rgb, [], None, "points cleared — next click starts a new object"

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
                    return gr.update(), [], "select an image first"
                exemplar_ids = [accepted_id] if (exemplar and accepted_id) else None
                if not text and not exemplar_ids:
                    return gr.update(), [], (
                        "provide text, or accept a mask first to use it as an exemplar"
                    )
                try:
                    result = client.segment_concept(
                        image_id=image["image_id"],
                        text=text or None,
                        exemplar_annotation_ids=exemplar_ids,
                    )
                except ApiError as exc:
                    return gr.update(), [], f"concept failed: {exc.detail}"
                instances = result["instances"]
                all_rings = [
                    feature_rings(i["polygon"], image["source_uri"]) for i in instances
                ]
                overlaid = draw_polygons(rgb, all_rings)
                ids = [i["annotation_id"] for i in instances]
                return overlaid, ids, f"{len(ids)} suggestion(s) proposed (not yet accepted)"

            def on_accept_all(ids: list[str], label: str):
                if not ids:
                    return "no suggestions to accept"
                for annotation_id in ids:
                    client.update_annotation(annotation_id, status="accepted",
                                             label=label or "unlabeled")
                return f"accepted {len(ids)} suggestion(s) as {label!r}"

            register_btn.click(on_register, inputs=path_box,
                               outputs=[image_dropdown, status_box])
            refresh_btn.click(on_refresh, outputs=image_dropdown)
            image_dropdown.change(
                on_select,
                inputs=image_dropdown,
                outputs=[image_meta, base_rgb, points_state, last_annotation,
                         accepted_annotation, status_box, display],
            )
            display.select(
                on_click,
                inputs=[image_meta, base_rgb, points_state, last_annotation,
                        click_mode, refine_check, label_box],
                outputs=[display, points_state, last_annotation, status_box],
            )
            clear_btn.click(on_clear, inputs=base_rgb,
                            outputs=[display, points_state, last_annotation, status_box])
            accept_btn.click(on_accept, inputs=[last_annotation, label_box],
                             outputs=[accepted_annotation, status_box])
            similar_btn.click(
                on_similar,
                inputs=[image_meta, base_rgb, accepted_annotation, concept_text,
                        use_exemplar],
                outputs=[display, suggestion_ids, status_box],
            )
            accept_all_btn.click(on_accept_all, inputs=[suggestion_ids, label_box],
                                 outputs=status_box)

        with gr.Tab("Full scene (tiled)"):
            gr.Markdown(
                "Runs a sliding-window text-prompt sweep over the whole scene "
                "as a background job — no downsampling, no HTTP timeout."
            )
            tiled_text = gr.Textbox(label="Text prompt", value="field")
            with gr.Row():
                tile_size = gr.Number(label="Tile size", value=1024, precision=0)
                overlap = gr.Number(label="Overlap", value=128, precision=0)
            tiled_btn = gr.Button("Start tiled job")
            job_id_box = gr.Textbox(label="Job id", interactive=False)
            poll_btn = gr.Button("Poll job")
            job_status_box = gr.Textbox(label="Job status", interactive=False, lines=6)

            def on_tiled(image: dict | None, text: str, tile: float, over: float):
                if image is None:
                    return "", "select an image on the Segment tab first"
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

            tiled_btn.click(on_tiled, inputs=[image_meta, tiled_text, tile_size, overlap],
                            outputs=[job_id_box, job_status_box])
            poll_btn.click(on_poll, inputs=job_id_box, outputs=job_status_box)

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

        demo.load(on_health, outputs=health_box)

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
