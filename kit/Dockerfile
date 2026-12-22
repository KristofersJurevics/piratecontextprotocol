FROM python:3.12-slim

ENV PCP_DB_PATH=/data/pcp.db PCP_MOUNT_PREFIX=/pcp/0.4 PYTHONDONTWRITEBYTECODE=1
WORKDIR /kit
COPY *.whl requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && groupadd -g 1000 pcp && useradd --uid 1000 --gid pcp -m pcp \
    && mkdir /data && chown pcp:pcp /data
COPY greetings/ ./greetings/
COPY weather/ ./weather/
COPY counter/ ./counter/
COPY relay/ ./relay/
USER pcp
EXPOSE 8765
CMD ["pcp", "serve"]
