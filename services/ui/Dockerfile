# UI container: gradio + httpx + raster display libs only — NO model stack.
# All model work happens in the api container; this one just renders and
# forwards clicks. NOT built in the authoring session.

FROM python:3.12-slim

WORKDIR /srv

COPY services/ui/ ./ui-service/
RUN pip install --no-cache-dir ./ui-service

ENV UI_API_URL=http://api:8000
EXPOSE 7860
CMD ["python", "-m", "ui"]
