#!/bin/bash

set -e

IMAGE_NAME="gmaps-scraper"
docker build -t $IMAGE_NAME .

echo "Running scraper"
docker run -v "$(pwd)/output:/app/output" $IMAGE_NAME