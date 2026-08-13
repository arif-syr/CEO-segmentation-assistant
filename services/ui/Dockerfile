# UI container: gradio + httpx + raster display libs only — NO model stack.
# All model work happens in the api container; this one just renders and
# forwards clicks.

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1

# rasterio needs GDAL and expat at runtime to open GeoTIFFs. Without them the
# import inside ui/render.py::_render_geotiff raises
# "ImportError: libexpat.so.1: cannot open shared object file" and every .tif
# fails to display — even though the api container reads the same file fine.
# Must stay in step with services/api/Dockerfile.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libexpat1 libgdal-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

COPY services/ui/ ./ui-service/
RUN pip install --no-cache-dir ./ui-service

ENV UI_API_URL=http://api:8000
EXPOSE 7860
CMD ["python", "-m", "ui"]
