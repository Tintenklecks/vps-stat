FROM python:3.12-slim

WORKDIR /app
COPY collector.py dashboard.py tracker.js ./
RUN useradd --create-home --uid 10001 analytics && mkdir /data && chown analytics:analytics /data
USER analytics

EXPOSE 7020
