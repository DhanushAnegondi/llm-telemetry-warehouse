FROM apache/spark:4.3.0
USER root
RUN pip install --no-cache-dir uv \
    && UV_PYTHON_INSTALL_DIR=/opt/python uv venv --python 3.12 /opt/venv \
    && useradd -u 1000 -M ltw \
    && uv pip install --no-cache --python /opt/venv/bin/python pandas pyarrow
COPY src/telemetry /opt/ltw/telemetry
ENV PYSPARK_PYTHON=/opt/venv/bin/python PYTHONPATH=/opt/ltw
USER ltw
